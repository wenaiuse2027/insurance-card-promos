# ... existing code ...
def fetch_promos_for_batch(client, banks_batch: list, today_str: str) -> list:
    prompt = f"""
今天是 {today_str}。請使用 Google 搜尋查詢台灣以下銀行「最新進行中」的信用卡繳保費分期或回饋優惠活動，並嚴格只回傳 JSON 陣列（不要有任何額外說明文字）：

銀行清單：{", ".join(banks_batch)}

【重要要求 - 務必完整拆解】：
1. 同一間銀行若有多種「不同活動」（例如：保費分期0利率活動、一次付清滿額加碼、各別信用卡本身的保費回饋等），請**務必拆分成多筆獨立的 JSON 物件**，絕對不要合併成一筆！
2. 舉例：像玉山銀行、台北富邦、國泰世華等大銀行，通常會有「全卡友分期/登錄活動」加上「數張主力卡各自的保費回饋」，請盡可能完整列出所有進行中的卡別與活動。
3. 請優先搜尋並參考各銀行官方保費優惠專頁（例如玉山銀行保費專區等）。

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
        return data if isinstance(data, list) else []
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
# ... existing code ...
