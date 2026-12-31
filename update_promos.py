import os
import json
import re
import time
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
        f"- {bank}：{BANK_URLS[bank]}"
        for bank in banks_batch
        if bank in BANK_URLS
    )
    url_hint_section = f"\n參考官方保費優惠專頁：\n{url_hints}\n" if url_hints else ""

    prompt = f"""
你是一位台灣信用卡與保費優惠整理專家。今天日期是 {today_str}。
請使用 Google 搜尋以下台灣銀行的「最新進行中（未過期）」信用卡繳保費優惠活動（含分期 0 利率與現金/點數回饋）：
{', '.join(banks_batch)}
{url_hint_section}
整理規則（非常重要）：
1. 若同一家銀行有多種不同卡別或不同活動（例如：全卡友分期活動、各主打卡片專屬回饋），請「完整拆解」成多筆獨立物件，禁止合併成一筆。
2. 僅保留活動結束日期 >= {today_str} 的進行中優惠。
3. 請直接輸出純 JSON 陣列（不要加任何其他說明文字），每個物件必須包含以下欄位：
   - id: 唯一字串（例如 "esun_01"）
   - bank_name: 銀行名稱（必須與清單一致）
   - card_name: 適用卡片名稱（例如 "Pi 拍錢包信用卡" 或 "全卡友"）
   - promo_type: "company_promo" (保險公司專屬活動) 或 "card_default" (各卡別本身優惠)
   - benefit_type: "installment" (分期)、"cashback" (回饋) 或 "both" (兩者皆有)
   - threshold_cap: 單筆門檻與回饋上限（例如 "單筆滿 3,000 元 / 回饋無上限"）
   - benefit_detail: 優惠內容詳情（簡潔清楚）
   - registration_url: 官方活動登錄網址（免登錄則留空字串 ""）
   - start_date: 開始日期 "YYYY-MM-DD"
   - end_date: 結束日期 "YYYY-MM-DD"
   - status: "active"
"""
    # 加入重試機制，遇到 429 限流時自動等待再重試（最多 2 次，避免卡太久）
    response = None
    for attempt in range(2):
        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.2,
                ),
            )
            break
        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                wait_sec = 20 * (attempt + 1)
                print(f"  -> 觸發 API 頻率限制 (429)，等待 {wait_sec} 秒後重試（第 {attempt + 1}/2 次）...", flush=True)
                time.sleep(wait_sec)
            else:
                print(f"  -> 發生錯誤，略過此批次：{err_msg}", flush=True)
                return []

    if not response or not response.text:
        return []

    try:
        data = extract_json_array(response.text)
        if isinstance(data, list):
            print(f"  -> 批次 {banks_batch} 成功取得 {len(data)} 筆資料", flush=True)
            return data
        return []
    except Exception as e:
        print(f"批次 {banks_batch} JSON 解析失敗: {e}", flush=True)
        return []


def fetch_promos_with_gemini(today_str: str) -> list:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("缺少 GEMINI_API_KEY 環境變數，請在 GitHub Secrets 中設定。")

    client = genai.Client(api_key=api_key, http_options={"timeout": 60000})
    all_results = []
    batch_size = 5  # 調回每批 5 間銀行（共 6 次請求），避免撞到免費方案限制

    for i in range(0, len(ALL_BANKS), batch_size):
        batch = ALL_BANKS[i:i + batch_size]
        print(f"正在查詢第 {i // batch_size + 1} 批：{', '.join(batch)}", flush=True)
        batch_data = fetch_promos_for_batch(client, batch, today_str)
        all_results.extend(batch_data)
        # 若還有下一批，先休息 15 秒避免觸發每分鐘請求上限
        if i + batch_size < len(ALL_BANKS):
            print("  -> 休息 15 秒後繼續下一批...", flush=True)
            time.sleep(15)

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
