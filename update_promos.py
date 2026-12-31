import os
import json
import re
import datetime
from google import genai
from google.genai import types

# 台灣 29 家主要發卡銀行完整清單
ALL_BANKS = [
    "台北富邦", "國泰世華", "台新銀行", "中國信託", "玉山銀行",
    "星展銀行", "永豐銀行", "聯邦銀行", "第一銀行", "華南銀行",
    "彰化銀行", "兆豐銀行", "台灣企銀", "合作金庫", "臺灣銀行",
    "土地銀行", "元大銀行", "凱基銀行", "遠東商銀", "上海商銀",
    "新光銀行", "渣打銀行", "滙豐銀行", "樂天信用卡", "王道銀行",
    "安泰銀行", "陽信銀行", "台中銀行", "三信商銀"
]

# 可選：為重點銀行指定官方保費優惠專頁網址，讓 AI 精準參考
BANK_URLS = {
    "玉山銀行": "https://www.esunbank.com/zh-tw/personal/credit-card/loan/insurance",
}


def extract_json_array(text: str) -> list:
    """從 AI 回覆文字中穩健擷取 JSON 陣列"""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\[.*\]", cleaned, flags=re.DOTALL)
    if not match:
        raise ValueError("找不到有效的 JSON 陣列格式")
    return json.loads(match.group(0))


def fetch_promos_for_batch(client, banks_batch: list, today_str: str) -> list:
    url_hints = "\n".join(
        [f"- {b} 官方保費專頁：{BANK_URLS[b]}" for b in banks_batch if b in BANK_URLS]
    )
    hint_section = f"\n參考官方網址：\n{url_hints}\n" if url_hints else ""

    prompt = f"""
今天是 {today_str}。請使用 Google 搜尋查詢台灣以下銀行「最新進行中」的信用卡繳保費分期或回饋優惠活動，並嚴格只回傳 JSON 陣列（不要有任何額外說明文字）：

銀行清單：{", ".join(banks_batch)}
{hint_section}
【重要要求 - 務必完整拆解】：
1. 同一間銀行若有多種「不同活動」（例如：保費分期0利率活動、一次付清滿額加碼、各別信用卡本身的保費回饋等），請**務必拆分成多筆獨立的 JSON 物件**，絕對不要合併成一筆！
2. 舉例：像玉山銀行、台北富邦、國泰世華等大銀行，通常會有「全卡友分期/登錄活動」加上「數張主力卡各自的保費回饋」，請盡可能完整列出所有進行中的卡別與活動。
3. 請優先搜尋並參考各銀行官方保費優惠專頁。

每筆物件必須包含以下欄位：
- id: 唯一字串（例如 "esun_1", "esun_2"）
- bank_name: 銀行名稱（必須與上述清單完全一致）
- card_name: 適用卡片名稱（例如 "Pi 拍錢包信用卡"、"玉山全卡友（保費分期）"）
- promo_type: "company_promo" 或 "card_default"
- benefit_type: "installment"（分期0利率）、"cashback"（現金回饋/點數）或 "both"（兩者皆有）
- threshold_cap: 單筆門檻與回饋上限（例如 "單筆滿 3,000 元 / 回饋無上限"）
- benefit_detail: 簡短清楚的優惠內容說明
- registration_url: 官方活動登錄或說明頁面網址（若免登錄或無專屬連結請填空字串 ""）
- start_date: YYYY-MM-DD
- end_date: YYYY-MM-DD（必須 >= {today_str}，請不要包含已結束的活動）
- status: "active"

若某銀行目前查無新保費優惠，才保留一筆該銀行一般國內保費扣繳權益作為預設資料。
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.2,
        ),
    )

    if not response.text:
        return []

    try:
        data = extract_json_array(response.text)
        if isinstance(data, list):
            print(f"  -> 批次 {banks_batch} 成功取得 {len(data)} 筆資料")
            return data
        return []
    except Exception as e:
        print(f"批次 {banks_batch} JSON 解析失敗: {e}")
        return []


def fetch_promos_with_gemini(today_str: str) -> list:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("缺少 GEMINI_API_KEY 環境變數，請在 GitHub Secrets 中設定。")

    client = genai.Client(api_key=api_key)
    all_results = []
    batch_size = 2  # 每次只查 2 間銀行，讓 AI 能完整列出各卡別與活動不被截斷

    for i in range(0, len(ALL_BANKS), batch_size):
        batch = ALL_BANKS[i:i + batch_size]
        print(f"正在查詢第 {i // batch_size + 1} 批：{', '.join(batch)}")
        batch_data = fetch_promos_for_batch(client, batch, today_str)
        all_results.extend(batch_data)

    if len(all_results) == 0:
        raise ValueError("所有批次均未回傳有效資料。")
    return all_results


def main():
    # 使用台灣時間 (UTC+8) 判斷日期
    tw_tz = datetime.timezone(datetime.timedelta(hours=8))
    today = datetime.datetime.now(tw_tz).date()
    tomorrow = today + datetime.timedelta(days=1)
    force_update = os.environ.get("FORCE_UPDATE", "false").lower() == "true"

    print(f"台灣時間：{today}，FORCE_UPDATE={force_update}")

    # 僅在每月 1 號、15 號、月底，或手動觸發 (workflow_dispatch) 時執行
    if not force_update and not (today.day in (1, 15) or tomorrow.day == 1):
        print("今日非排程更新日，略過執行。")
        return

    today_str = today.strftime("%Y-%m-%d")
    results = fetch_promos_with_gemini(today_str)

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print(f"成功更新 data.json，共寫入 {len(results)} 筆優惠資料！")


if __name__ == "__main__":
    main()
