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
    # 加入重試機制，遇到 429 限流時自動等待再重試
    response = None
    for attempt in range(3):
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
                wait_sec = 30 * (attempt + 1)
                print(f"  -> 觸發 API 頻率限制 (429)，等待 {wait_sec} 秒後重試（第 {attempt + 1}/3 次）...")
                time.sleep(wait_sec)
            else:
                raise e

    if not response or not response.text:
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
    batch_size = 5  # 調回每批 5 間銀行（共 6 次請求），避免撞到免費方案限制

    for i in range(0, len(ALL_BANKS), batch_size):
        batch = ALL_BANKS[i:i + batch_size]
        print(f"正在查詢第 {i // batch_size + 1} 批：{', '.join(batch)}")
        batch_data = fetch_promos_for_batch(client, batch, today_str)
        all_results.extend(batch_data)
        # 若還有下一批，先休息 15 秒避免觸發每分鐘請求上限
        if i + batch_size < len(ALL_BANKS):
            print("  -> 休息 15 秒後繼續下一批...")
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
