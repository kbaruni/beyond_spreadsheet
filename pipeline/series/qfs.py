# =========================================================
# series/qfs.py — Stats SA Quarterly Financial Statistics (P0044)
# =========================================================
# Cleaning settings: only what differs from src/cleaner.py DEFAULT_PROFILE.
PROFILE = {
    # Columns are headed "June 2025" etc. and mean "quarter ended June 2025"
    "period_frequency": "quarter",
}

# Table key -> PDF pages (June 2025 edition)
TABLES = {
    "tableA_B_turnover":        "4",
    "tableC_inventories":       "5",
    "table1_all_industries":    "10,11",
    "table2_mining":            "12,13",
    "table3_manufacturing":     "14,15",
    "table4_electricity":       "16,17",
    "table5_construction":      "18,19",
    "table6_trade":             "20,21",
    "table7_transport":         "22,23",
    "table8_real_estate":       "24,25",
    "table9_community":         "26,27",
    "table10_ratios":           "28,29",
    "tableD_E_confidence":      "30",
    "tableF_cutoffs":           "31",
}
