"""
【役割】US-GAAP タグ → 内部項目名の対応表
【呼び出し元】companyfacts_to_xbrl_store.py
【状態】手動ツール。一覧: us_financial_analysis/README.md

US-GAAP tag → internal field name mapping.

Maps SEC EDGAR companyfacts US-GAAP tags to the same field names
used in the Japanese xbrl_store, enabling code reuse across both pipelines.

Each entry: internal_field_name → [list of US-GAAP tags to try, in priority order]
"""

# === P/L (Income Statement) ===
PL_TAGS = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "Revenues",
        "RevenuesNetOfInterestExpense",  # Banks (GS, MS etc.)
        "InterestAndDividendIncomeOperating",  # Banks (FITB, RF, TFC etc.)
        "RealEstateRevenueNet",  # REITs
        "ElectricDomesticRegulatedRevenue",  # Utilities (XEL)
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "RegulatedAndUnregulatedOperatingRevenue",  # Utilities (DTE)
        "InterestIncomeOperating",  # Credit cards (SYF)
        "OperatingLeaseLeaseIncome",  # REITs (EQR, CPT etc.)
        "GrossInvestmentIncomeOperating",  # BDC 総投資収益 (FSK/GBDC/MAIN/OBDC/OCSL/TSLX 6/6社で実測 2026-07-11)
        "InvestmentIncomeOperating",  # 投資会社 (防御的追加)
    ],
    "cost_of_sales": [
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
        "CostOfRevenue",
    ],
    "gross_profit": [
        "GrossProfit",
    ],
    "sga_expense": [
        "SellingGeneralAndAdministrativeExpense",
    ],
    "research_development": [
        "ResearchAndDevelopmentExpense",
        "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "interest_expense": [
        "InterestExpense",
        "InterestExpenseDebt",
        "InterestExpenseOperating",
        # --- 拡張カバレッジ: 大企業（TSLA, GOOGL等）が使う集約タグ ---
        "InterestExpenseNonoperating",
        "InterestAndDebtExpense",
        "InterestExpenseBorrowings",
        "InterestExpenseLongTermDebt",
        "InterestExpenseDebtExcludingAmortization",
        "InterestExpenseOther",
    ],
    "interest_income": [
        "InterestIncomeExpenseNet",
        "InvestmentIncomeInterest",
    ],
    "paid_in_kind_interest": [  # PIK利息（US-GAAP独自・非現金利息費用）
        "PaidInKindInterest",
    ],
    "noncash_interest_expense": [  # 非現金利息費用（PIK含む）
        "NoncashInterestExpense",
        "AmortizationOfDebtDiscountPremium",
    ],
    "investment_income_pik": [  # PIK収入（BDC/CEF）
        "InvestmentIncomePaymentInKindInterest",
        "PaymentInKindInterest",
    ],
    "investment_income_total": [  # 総投資収益（BDC/CEF/投資会社）
        "GrossInvestmentIncomeOperating",  # BDC 6/6社で実在 (pik_income_ratio の分母。2026-07-11)
        "InvestmentIncomeInvestment",
        "InvestmentIncomeInterestAndDividend",
    ],
    "income_before_tax": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "income_tax": [
        "IncomeTaxExpenseBenefit",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
        # 最後の手段: Booking は FY2025 の 10-K で NetIncomeLoss を使わずこれだけで報告 (2026-12-14 実測)
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ],
    "net_income_attributable": [
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        "NetIncomeLoss",
    ],
    "comprehensive_income": [
        "ComprehensiveIncomeNetOfTax",
        "ComprehensiveIncomeNetOfTaxIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "eps_basic": [
        "EarningsPerShareBasic",
    ],
    "eps_diluted": [
        "EarningsPerShareDiluted",
    ],
    # --- 2026-12-19 追加: 株主還元・税の表示用 (companyfacts にあるが拾っていなかった項目) ---
    "effective_tax_rate": [  # 実効税率 (0.17 のような比率)
        "EffectiveIncomeTaxRateContinuingOperations",
    ],
    "dividends_per_share": [  # 1株配当 (宣言ベース。無ければ支払ベース)
        "CommonStockDividendsPerShareDeclared",
        "CommonStockDividendsPerShareCashPaid",
    ],
    "weighted_shares_diluted": [  # 希薄化後の期中平均株式数
        "WeightedAverageNumberOfDilutedSharesOutstanding",
    ],
}

# === B/S (Balance Sheet) ===
BS_TAGS = {
    # Assets
    "total_assets": [
        "Assets",
    ],
    "current_assets": [
        "AssetsCurrent",
    ],
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsAndShortTermInvestments",
    ],
    "short_term_investments": [
        "ShortTermInvestments",
        "AvailableForSaleSecuritiesCurrent",
        "MarketableSecuritiesCurrent",
    ],
    "accounts_receivable": [
        "AccountsReceivableNetCurrent",
        "AccountsReceivableNet",
    ],
    "interest_receivable": [  # 未収利息
        "InterestReceivable",
        "InterestReceivableCurrent",
    ],
    "financing_receivable_net": [  # 融資債権残高（BDC・ノンバンク等）
        "FinancingReceivableNet",
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss",
    ],
    "financing_receivable_nonaccrual": [  # 非稼働融資債権
        "FinancingReceivableNonaccrualStatusAmount",
        "FinancingReceivableRecordedInvestmentNonaccrualStatus",
    ],
    "allowance_for_credit_loss": [  # 貸倒引当金（CECL後）
        "AllowanceForCreditLosses",
        "AllowanceForDoubtfulAccountsReceivableCurrent",
        "AllowanceForLoanAndLeaseLosses",
    ],
    "level_3_assets": [  # レベル3資産（公正価値）
        "FairValueMeasurementsNonrecurringValueMeasurementLevel3",
        "AssetsFairValueDisclosure",
    ],
    "inventories": [
        "InventoryNet",
        "InventoryFinishedGoodsNetOfReserves",
    ],
    "other_current_assets": [
        "OtherAssetsCurrent",
        "PrepaidExpenseAndOtherAssetsCurrent",
    ],
    "non_current_assets": [
        "AssetsNoncurrent",
    ],
    "ppe_net": [
        "PropertyPlantAndEquipmentNet",
    ],
    "goodwill": [
        "Goodwill",
    ],
    "intangible_assets": [
        "IntangibleAssetsNetExcludingGoodwill",
        "FiniteLivedIntangibleAssetsNet",
    ],
    "long_term_investments": [
        "LongTermInvestments",
        "AvailableForSaleSecuritiesNoncurrent",
        "MarketableSecuritiesNoncurrent",
    ],
    "other_non_current_assets": [
        "OtherAssetsNoncurrent",
    ],

    # Liabilities
    "total_liabilities": [
        "Liabilities",
    ],
    "current_liabilities": [
        "LiabilitiesCurrent",
    ],
    "accounts_payable": [
        "AccountsPayableCurrent",
        "AccountsPayable",
    ],
    "short_term_debt": [
        "ShortTermBorrowings",
        "CommercialPaper",
    ],
    "current_portion_long_term_debt": [
        "LongTermDebtCurrent",
    ],
    "accrued_liabilities": [
        "AccruedLiabilitiesCurrent",
    ],
    "interest_payable": [  # 未払利息
        "InterestPayableCurrent",
        "InterestPayable",
    ],
    "deferred_revenue_current": [
        "ContractWithCustomerLiabilityCurrent",
        "DeferredRevenueCurrent",
    ],
    "other_current_liabilities": [
        "OtherLiabilitiesCurrent",
    ],
    "non_current_liabilities": [
        "LiabilitiesNoncurrent",
    ],
    "long_term_debt": [
        "LongTermDebtNoncurrent",
        "LongTermDebt",
    ],
    "deferred_revenue_non_current": [
        "ContractWithCustomerLiabilityNoncurrent",
        "DeferredRevenueNoncurrent",
    ],
    "other_non_current_liabilities": [
        "OtherLiabilitiesNoncurrent",
    ],

    # Equity
    "total_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "common_stock": [
        "CommonStockValue",
        "CommonStocksIncludingAdditionalPaidInCapital",
    ],
    "additional_paid_in_capital": [
        "AdditionalPaidInCapital",
        "AdditionalPaidInCapitalCommonStock",
    ],
    "retained_earnings": [
        "RetainedEarningsAccumulatedDeficit",
    ],
    "treasury_stock": [
        "TreasuryStockValue",
    ],
    "accumulated_other_comprehensive_income": [
        "AccumulatedOtherComprehensiveIncomeLossNetOfTax",
    ],
    "noncontrolling_interests": [
        "MinorityInterest",
        "MinorityInterestInNetAssetsOfConsolidatedEntities",
    ],
    "shares_outstanding": [
        "CommonStockSharesOutstanding",
    ],
    # --- 2026-12-19 追加: リース (ASC 842) ---
    "operating_lease_liability": [  # オペレーティング・リース負債 (流動 + 非流動の合計)
        "OperatingLeaseLiability",
    ],
    "operating_lease_liability_current": [
        "OperatingLeaseLiabilityCurrent",
    ],
    "operating_lease_liability_noncurrent": [
        "OperatingLeaseLiabilityNoncurrent",
    ],
    "operating_lease_rou_asset": [  # 使用権資産
        "OperatingLeaseRightOfUseAsset",
    ],
}

# === C/F (Cash Flow Statement) ===
CF_TAGS = {
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "investing_cash_flow": [
        "NetCashProvidedByUsedInInvestingActivities",
        "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
    ],
    "financing_cash_flow": [
        "NetCashProvidedByUsedInFinancingActivities",
        "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
    ],
    "depreciation_amortization": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
    ],
    "dividends_paid": [
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
        "PaymentsOfOrdinaryDividends",
    ],
    "share_repurchases": [
        "PaymentsForRepurchaseOfCommonStock",
        "PaymentsForRepurchaseOfEquity",
    ],
    "acquisitions": [
        "PaymentsToAcquireBusinessesNetOfCashAcquired",
        "PaymentsToAcquireBusinessesGross",
    ],
    "interest_paid_cf": [  # CF利息支払額（現金ベース）
        "InterestPaidNet",
        "InterestPaid",
    ],
    "interest_received_cf": [  # CF利息受取額
        "InterestReceivedCashFlow",
        "ProceedsFromInterestReceived",
    ],
    # --- 2026-12-19 追加 ---
    "share_based_compensation": [  # 株式報酬費用 (現金の出ない費用。営業CF の調整項目)
        "ShareBasedCompensation",
        "AllocatedShareBasedCompensationExpense",
    ],
    "income_taxes_paid": [  # 法人税の支払額
        "IncomeTaxesPaidNet",
        "IncomeTaxesPaid",
    ],
    # --- 2026-12-19 追加 (2): 企業ページの「三表のつながり」で CF の中身を説明する項目 ---
    # 同じ意味の項目が複数ある時は先頭から1つだけ採る (足し合わせない)。上位・下位の項目を足すと二重に数えるため、
    # 説明しきれない分はサイト側で「その他」として出す
    "proceeds_from_debt": [  # 借入・社債の発行による収入 (長期)
        "ProceedsFromIssuanceOfLongTermDebt",
        "ProceedsFromIssuanceOfDebt",
        "ProceedsFromDebtNetOfIssuanceCosts",
        "ProceedsFromIssuanceOfSeniorLongTermDebt",
        "ProceedsFromIssuanceOfLongTermDebtAndCapitalSecuritiesNet",
        "ProceedsFromDebtMaturingInMoreThanThreeMonths",
        "ProceedsFromNotesPayable",
    ],
    "repayments_of_debt": [  # 借入・社債の返済 (長期)
        "RepaymentsOfLongTermDebt",
        "RepaymentsOfDebt",
        "RepaymentsOfSeniorDebt",
        "RepaymentsOfLongTermDebtAndCapitalSecurities",
        "RepaymentsOfDebtMaturingInMoreThanThreeMonths",
        "RepaymentsOfNotesPayable",
    ],
    # 借りては返す回転型の借入。借りた額と返した額を対で持ち、サイト側で純額にする。
    # 上の「借入・返済」の列に混ぜると、借りた側と返した側が別の系統から選ばれて片側だけが出る
    # (例: Southside Bancshares は FHLB への返済 42.8億ドルだけが出て、FHLB からの借入 37.6億ドルは「その他」に落ちた)
    "proceeds_lines_of_credit": [  # 銀行の融資枠 (クレジットライン) から借りた額
        "ProceedsFromLongTermLinesOfCredit",
        "ProceedsFromLinesOfCredit",
    ],
    "repayments_lines_of_credit": [
        "RepaymentsOfLongTermLinesOfCredit",
        "RepaymentsOfLinesOfCredit",
    ],
    "proceeds_fhlb_advances": [  # 連邦住宅貸付銀行 (FHLB) からの借入。米国の銀行の資金繰り
        "ProceedsFromFederalHomeLoanBankBorrowings",
    ],
    "repayments_fhlb_advances": [
        "RepaymentsOfFederalHomeLoanBankBorrowings",
    ],
    "proceeds_short_term_debt": [  # 短期借入 (総額で出す会社)。純額の項目は net_short_term_borrowings
        "ProceedsFromShortTermDebt",
    ],
    "repayments_short_term_debt": [
        "RepaymentsOfShortTermDebt",
    ],
    "net_short_term_borrowings": [  # 短期借入・CP の純増減 (符号つき)
        "ProceedsFromRepaymentsOfShortTermDebt",
        "ProceedsFromRepaymentsOfCommercialPaper",
        "ProceedsFromRepaymentsOfShortTermDebtMaturingInThreeMonthsOrLess",
        "ProceedsFromRepaymentsOfLinesOfCredit",
    ],
    "proceeds_from_stock_issuance": [  # 株式の発行による収入 (増資・ストックオプションの行使)
        "ProceedsFromIssuanceOfCommonStock",
        "ProceedsFromIssuanceOrSaleOfEquity",
        "ProceedsFromIssuanceOfSharesUnderIncentiveAndShareBasedCompensationPlansIncludingStockOptions",
        "ProceedsFromStockOptionsExercised",
        "ProceedsFromIssuanceInitialPublicOffering",
    ],
    "payments_tax_withholding_sbc": [  # 株式報酬の権利確定時に会社が納める源泉税 (株式で払う分を現金で肩代わり)
        "PaymentsRelatedToTaxWithholdingForShareBasedCompensation",
    ],
    "finance_lease_payments": [  # ファイナンス・リース債務の返済
        "FinanceLeasePrincipalPayments",
        "RepaymentsOfLongTermCapitalLeaseObligations",
    ],
    "purchases_of_investments": [  # 有価証券・投資の取得
        "PaymentsToAcquireInvestments",
        "PaymentsToAcquireMarketableSecurities",
        "PaymentsToAcquireAvailableForSaleSecuritiesDebt",
        "PaymentsToAcquireAvailableForSaleSecurities",
        "PaymentsToAcquireShortTermInvestments",
    ],
    "proceeds_sale_maturity_investments": [  # 有価証券の売却・満期償還 (合計で出す会社)
        "ProceedsFromSaleMaturityAndCollectionsOfInvestments",
        "ProceedsFromSaleAndMaturityOfMarketableSecurities",
        "ProceedsFromSaleAndMaturityOfAvailableForSaleSecurities",
        "ProceedsFromSaleMaturityAndCollectionOfShortTermInvestments",
    ],
    "proceeds_maturities_investments": [  # 満期償還だけ (売却と別の行で出す会社。Apple など)
        "ProceedsFromMaturitiesPrepaymentsAndCallsOfAvailableForSaleSecurities",
        "ProceedsFromMaturitiesPrepaymentsAndCallsOfShortTermInvestments",
    ],
    "proceeds_sales_investments": [  # 売却だけ
        "ProceedsFromSaleOfAvailableForSaleSecuritiesDebt",
        "ProceedsFromSaleOfAvailableForSaleSecurities",
        "ProceedsFromSaleOfShortTermInvestments",
    ],
    "purchases_of_intangibles": [  # 無形資産・ソフトウェアの取得
        "PaymentsToAcquireIntangibleAssets",
        "PaymentsToDevelopSoftware",
        "PaymentsForSoftware",
    ],
    "proceeds_sale_ppe": [
        "ProceedsFromSaleOfPropertyPlantAndEquipment",
    ],
    # 運転資本の増減。米国の項目は「残高の増加 = プラス」。資産 (売上債権・在庫) の増加は現金の減少なので、
    # サイト側 (generate_us_tw_companies.py) で符号を反転して日本の CF と同じ向きにそろえる
    "change_receivables": [
        "IncreaseDecreaseInAccountsReceivable",
        "IncreaseDecreaseInAccountsAndNotesReceivable",
        "IncreaseDecreaseInReceivables",
    ],
    "change_inventories": [
        "IncreaseDecreaseInInventories",
    ],
    "change_payables": [
        "IncreaseDecreaseInAccountsPayable",
        "IncreaseDecreaseInAccountsPayableTrade",
        "IncreaseDecreaseInAccountsPayableAndAccruedLiabilities",
    ],
    "deferred_income_taxes": [  # 繰延税金 (現金の出ない税金費用。営業CF の調整項目)
        "DeferredIncomeTaxExpenseBenefit",
        "DeferredIncomeTaxesAndTaxCredits",
    ],
    "impairment_charges": [  # 減損 (現金の出ない損失)
        "AssetImpairmentCharges",
        "GoodwillImpairmentLoss",
        "GoodwillAndIntangibleAssetImpairment",
        "ImpairmentOfLongLivedAssetsHeldForUse",
    ],
    "fx_effect_on_cash": [  # 為替が現金に与えた影響
        "EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations",
        "EffectOfExchangeRateOnCashAndCashEquivalents",
    ],
    "cash_end_of_period": [  # CF 計算書の期末残高 (拘束性の現金を含む。貸借対照表の現金とずれる会社がある)
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations",
    ],
    # 銀行: 預金 (財務CF) と貸出金 (投資CF) が現金の動きの大半を占める
    "net_change_deposits": [  # 預金の純増減 (増加 = 現金が入る)
        "IncreaseDecreaseInDeposits",
    ],
    "net_change_loans": [  # 貸出金の純増減 (支払額がプラス = 貸出が増えて現金が出る。サイト側で反転)
        "PaymentsForProceedsFromLoansAndLeases",
        "PaymentsForProceedsFromLoansReceivable",
    ],
    "provision_for_credit_losses": [  # 貸倒引当金の繰入 (現金の出ない費用)
        "ProvisionForLoanLeaseAndOtherLosses",
        "ProvisionForLoanAndLeaseLosses",
        "ProvisionForLoanLossesExpensed",
        "ProvisionForDoubtfulAccounts",
    ],
    # 不動産 (REIT)・事業の売却
    "purchases_of_real_estate": [
        "PaymentsToAcquireRealEstate",
        "PaymentsToAcquireAndDevelopRealEstate",
        "PaymentsToAcquireCommercialRealEstate",
        # PaymentsToDevelopRealEstateAssets は入れない: 宅地開発の会社では営業CF 側の支出 (Forestar は投資CF -0.3 に対して 1,000)
    ],
    "proceeds_sale_real_estate": [
        "ProceedsFromSaleOfRealEstateHeldforinvestment",
        "ProceedsFromSaleOfRealEstate",
    ],
    "proceeds_divestitures": [  # 事業の売却収入
        "ProceedsFromDivestitureOfBusinesses",
        "ProceedsFromDivestitureOfBusinessesNetOfCashDivested",
        "ProceedsFromDivestitureOfBusinessesAndInterestsInAffiliates",
    ],
    # 運転資本 (続き)。負債の増加 = 現金が残る
    "change_deferred_revenue": [  # 前受収益・契約負債の増減 (SaaS など前払いを受ける会社で大きい)
        "IncreaseDecreaseInContractWithCustomerLiability",
        "IncreaseDecreaseInDeferredRevenue",
    ],
    "change_accrued_liabilities": [
        "IncreaseDecreaseInAccruedLiabilities",
        "IncreaseDecreaseInAccruedLiabilitiesAndOtherOperatingLiabilities",
        "IncreaseDecreaseInOtherAccruedLiabilities",
    ],
}

# === Derived metrics (calculated, not from XBRL directly) ===
DERIVED_METRICS = {
    "free_cash_flow": "operating_cash_flow - capex",
    "gross_margin": "gross_profit / revenue * 100",
    "operating_margin": "operating_income / revenue * 100",
    "net_margin": "net_income / revenue * 100",
    "roe": "net_income / total_equity * 100",
    "roa": "net_income / total_assets * 100",
    "equity_ratio": "total_equity / total_assets * 100",
    "debt_equity_ratio": "total_liabilities / total_equity",
    "current_ratio": "current_assets / current_liabilities * 100",
    "ebitda": "operating_income + depreciation_amortization",
    "per": "stock_price / eps_diluted",  # needs market data
    "pbr": "stock_price / (total_equity / shares_outstanding)",  # needs market data
    "dividend_yield": "dividends_per_share / stock_price * 100",  # needs market data
    "payout_ratio": "dividends_paid / net_income * 100",
    # PIK / credit stress (documentation only; logic lives in us_analyzer.calculate_derived_metrics)
    "cash_interest_coverage_ratio": "abs(interest_paid_cf) / interest_expense",  # A1
    "noncash_interest_ratio": "(interest_expense - abs(interest_paid_cf)) / interest_expense * 100",  # A2
    "pik_interest_abs": "paid_in_kind_interest OR (interest_expense - abs(interest_paid_cf))",  # A3
    "accrued_interest_growth": "delta_interest_receivable / interest_income * 100",  # A4
    "interest_coverage_ratio": "operating_income / interest_expense",  # B1
    "cash_icr": "operating_cash_flow / abs(interest_paid_cf)",  # B2
    "short_term_debt_ratio": "(short_term_debt + current_portion_long_term_debt) / total_interest_bearing_debt * 100",  # B4
    "pik_income_ratio": "investment_income_pik / investment_income_total * 100",  # C1 (BDC/CEF)
    "nonaccrual_ratio": "financing_receivable_nonaccrual / financing_receivable_net * 100",  # C4
    "credit_loss_coverage": "allowance_for_credit_loss / financing_receivable_net * 100",  # C3
}

# Combine all tag mappings
ALL_TAGS = {**PL_TAGS, **BS_TAGS, **CF_TAGS}

# 補助の項目 (2026-12-19 追加: 株主還元・株式報酬・リース・税の表に使う)。これだけしか値の無い期は store に作らない
# (売上も資産も無い「希薄化後株式数だけの年度」ができて、年度の一覧が変わるのを防ぐ)
SUPPLEMENT_FIELDS = frozenset({
    "effective_tax_rate", "dividends_per_share", "weighted_shares_diluted",
    "operating_lease_liability", "operating_lease_liability_current", "operating_lease_liability_noncurrent",
    "operating_lease_rou_asset", "share_based_compensation", "income_taxes_paid",
    # 追加 (2): CF の中身
    "proceeds_from_debt", "repayments_of_debt", "net_short_term_borrowings", "proceeds_from_stock_issuance",
    "payments_tax_withholding_sbc", "finance_lease_payments", "purchases_of_investments",
    "proceeds_sale_maturity_investments", "proceeds_maturities_investments", "proceeds_sales_investments",
    "purchases_of_intangibles", "proceeds_sale_ppe", "change_receivables", "change_inventories", "change_payables",
    "deferred_income_taxes", "impairment_charges", "fx_effect_on_cash", "cash_end_of_period",
    "net_change_deposits", "net_change_loans", "provision_for_credit_losses", "purchases_of_real_estate",
    "proceeds_sale_real_estate", "proceeds_divestitures", "change_deferred_revenue", "change_accrued_liabilities",
    "proceeds_lines_of_credit", "repayments_lines_of_credit", "proceeds_fhlb_advances", "repayments_fhlb_advances",
    "proceeds_short_term_debt", "repayments_short_term_debt",
})

# 予備の項目 (2026-12-19 追加)。上の ALL_TAGS で値が取れなかった (無い・0) 期だけ、この順で探す。
# ALL_TAGS の列に足さないのは、変換が「その期の書類にある値」を「後の書類の比較数字」より先に採るため。
# 同じ列に入れると、その期の書類にある別名 (内訳の一部であることが多い) が、後の書類にある本来の項目を押しのける
# (例: Antero Resources 2013 Q3 の設備投資 18.5億ドル → 「その他の有形固定資産」322万ドル)。
FALLBACK_TAGS = {
    "capex": [  # 本来の項目を使わない会社 (NVIDIA・Amazon など)。無形資産・ソフトウェアを含む設備投資
        "PaymentsToAcquireProductiveAssets",
        "PaymentsForCapitalImprovements",           # 不動産 (REIT): 保有物件への資本的支出
        "PaymentsToAcquireOilAndGasPropertyAndEquipment",
        "PaymentsToExploreAndDevelopOilAndGasProperties",   # 石油・ガス: 探鉱・開発への支出
    ],
    "proceeds_sale_ppe": [
        "ProceedsFromSaleOfProductiveAssets",
    ],
    "proceeds_from_debt": [
        "ProceedsFromConvertibleDebt",
        "ProceedsFromIssuanceOfSecuredDebt",
        "ProceedsFromIssuanceOfUnsecuredDebt",
        "ProceedsFromIssuanceOfOtherLongTermDebt",
        "ProceedsFromIssuanceOfSubordinatedLongTermDebt",
        "ProceedsFromRelatedPartyDebt",
        "ProceedsFromOtherDebt",
        "ProceedsFromBankDebt",
        "ProceedsFromIssuanceOfMediumTermNotes",
    ],
    "repayments_of_debt": [
        "RepaymentsOfConvertibleDebt",
        "RepaymentsOfSecuredDebt",
        "RepaymentsOfUnsecuredDebt",
        "RepaymentsOfOtherLongTermDebt",
        "RepaymentsOfSubordinatedDebt",
        # RepaymentsOfRelatedPartyDebt は入れない: 財務CF の説明に効いたのは 52社中 29% (注記だけの開示が多い)
        "RepaymentsOfOtherDebt",
        "RepaymentsOfBankDebt",
        "RepaymentsOfMediumTermNotes",
    ],
    "proceeds_from_stock_issuance": [
        "ProceedsFromIssuanceOfPrivatePlacement",
        "ProceedsFromIssuanceOfPreferredStockAndPreferenceStock",
        "ProceedsFromIssuanceOfConvertiblePreferredStock",
        "ProceedsFromWarrantExercises",
        "ProceedsFromStockPlans",
        "ProceedsFromIssuanceOfWarrants",
    ],
    "purchases_of_investments": [
        # PaymentsToAcquireHeldToMaturitySecurities は入れない: 投資CF の説明に効いたのは 43社中 53% (偶然と同じ)
        "PaymentsToAcquireOtherInvestments",
        "PaymentsToAcquireEquityMethodInvestments",
    ],
    "proceeds_maturities_investments": [
        "ProceedsFromMaturitiesPrepaymentsAndCallsOfHeldToMaturitySecurities",
    ],
}
