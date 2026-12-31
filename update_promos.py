import datetime
import json
import os
import re
from google import genai
from google.genai import types

# 台灣 29 家主要發卡銀行完整清單
ALL_BANKS = [
    "台北富邦", "國泰世華", "台新銀行", "中國信託", "玉山銀行",
    "星展銀行", "永豐銀行", "聯邦銀行", "第一銀行", "華南銀行",
    "彰化銀行", "兆豐銀行", "台灣企銀", "合作金庫", "臺灣銀行",
    "土地銀行", "元大銀行", "凱基銀行", "遠東商銀", "上海商銀",
    "新光銀行", "渣打銀行", "滙豐銀行", "樂天信用卡", "王道銀行",
    "安泰銀行", "陽信銀行", "台中銀行", "三信商銀",
]

OUTPUT_FILE = "data.json"


def is_scheduled_day(today: datetime.date) -> bool:
    """僅在每月 1 號、15 號或當月最後一天執行"""
    tomorrow = today + datetime.timedelta(days=1)
    return today.day in (1, 15) or tomorrow.day == 1


def extract_json_array(text: str):
    """從模型回覆中安全擷取 JSON 陣列"""
    cleaned = text.strip()
    # 移除常見的 markdown 程式碼區塊標記
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\[.*\]", cleaned, re.DOTALL)
    if match:
        return json.loads(match.group(0))
    return json.loads(cleaned)


def fetch_promos_with_gemini(today_str: str) -> list:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("缺少 GEMINI_API_KEY 環境變數，請在 GitHub Secrets 中設定。")

    client = genai.Client(api_key=api_key)
    prompt = f"""
今天是 {today_str}。請使用 Google 搜尋查詢台灣以下 29 家銀行「最新進行中」的信用卡繳保費分期或回饋優惠活動，並嚴格只回傳 JSON 陣列（不要有任何額外說明文字）：

銀行清單：{", ".join(ALL_BANKS)}

每筆物件必須包含以下欄位：
- id: 唯一字串（例如 "b01_1"）
- bank_name: 銀行名稱（必須與上述清單完全一致）
- card_name: 適用卡片名稱（例如 "富邦 J 卡" 或 "全卡友"）
- promo_type: "company_promo" 或 "card_default"
- benefit_type: "installment"（分期0利率）、"cashback"（現金回饋/點數）或 "both"（兩者皆有）
- threshold_cap: 單筆門檻與回饋上限（例如 "單筆滿 3,000 元 / 回饋無上限"）
- benefit_detail: 簡短清楚的優惠內容說明
- registration_url: 官方活動登錄或說明頁面網址（若免登錄或無專屬連結請填空字串 ""）
- start_date: YYYY-MM-DD
- end_date: YYYY-MM-DD（必須 >= {today_str}，請不要包含已結束的活動）
- status: "active"

若某銀行目前查無新保費優惠，請仍保留一筆該銀行一般國內保費扣繳權益作為預設資料，確保每間銀行都有資料。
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
        raise ValueError("Gemini 未回傳任何文字內容。")

    try:
        data = extract_json_array(response.text)
    except Exception as e:
        print("=== Gemini 原始回覆（解析 JSON 失敗） ===")
        print(response.text[:1000])
        raise ValueError(f"JSON 解析失敗: {e}")

    if not isinstance(data, list) or len(data) == 0:
        raise ValueError("Gemini 回傳的資料不是有效的非空 JSON 陣列。")
    return data


def main():
    today = datetime.date.today()
    force_run = os.environ.get("FORCE_UPDATE", "").lower() == "true"

    if not force_run and not is_scheduled_day(today):
        print(f"今日 ({today}) 非每月 1 號、15 號或月底，略過更新。")
        return

    today_str = today.isoformat()
    print(f"開始執行自動更新：{today_str}")
    promos = fetch_promos_with_gemini(today_str)

    # 過濾掉已過期的活動
    active_promos = [
        p for p in promos
        if p.get("end_date", "9999-12-31") >= today_str and p.get("status") != "expired"
    ]

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(active_promos, f, ensure_ascii=False, indent=2)

    print(f"更新完成！共寫入 {len(active_promos)} 筆最新優惠至 {OUTPUT_FILE}。")


if __name__ == "__main__":
    main()
