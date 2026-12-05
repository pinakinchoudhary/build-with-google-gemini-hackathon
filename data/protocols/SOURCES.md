# Protocol sources

The PDFs are public government documents. They are not committed; run `scripts/fetch_protocols.sh` to download them.
Every rule in `asha_tai/rules/*.yaml` cites one of these by document and page.

| File | Document | Used for |
|---|---|---|
| `mohfw_sba_guidelines_anc_skilled_attendance_2010.pdf` | MoHFW, *Guidelines for Antenatal Care and Skilled Attendance at Birth by ANMs/LHVs/SNs* (2010) — https://nhm.gov.in/images/pdf/programmes/maternal-health/guidelines/sba_guidelines_for_skilled_attendance_at_birth.pdf | BP ≥140/90, DBP >110, pre-eclampsia signs, Hb <7 / 7–11, JSY amounts (annexure); protocol Q&A |
| `asha_module6_skills_that_save_lives_nhsrc.pdf` | NHSRC, *ASHA Module 6: Skills that Save Lives* — https://www.nhsrcindia.org/sites/default/files/2021-05/Skills%20that%20Save%20Lives%20ASHA%20Module%206%20English.pdf | Bleeding, convulsions (scanned: cited by page, not indexed for search) |
| `asha_induction_module_english.pdf` | NHM, *Induction Training Module for ASHAs* — https://nhm.gov.in/images/pdf/communitisation/asha/ASHA_Induction_Module_English.pdf | Danger signs an ASHA is trained to spot; protocol Q&A |
| `mcp_card_english_nhm.pdf` | MoHFW/NHM, *Mother and Child Protection Card* — https://nhm.gov.in/New_Updates_2018/NHM_Components/Immunization/Guildelines_for_immunization/MCP_Card_English_version.pdf | Reduced fetal movement, water breaking, abdominal pain, fever, breathlessness; protocol Q&A |
| `jssk_dietary_norms_operational_guidelines_2018.pdf` | MoHFW, *JSSK Dietary Norms operational guidelines* (2018) — https://nhm.gov.in/New_Updates_2018/NHM_Components/RMNCHA/MH/Guidelines/JSSK_Final_English.pdf | JSSK entitlements (free care, no cash) |
| `pib_pmmvy_backgrounder_2025-08-24.pdf` | PIB backgrounder on PMMVY (Aug 2025) — https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/aug/doc2025825619601.pdf | PMMVY ₹5,000 / ₹6,000 (second child, girl) |
| `wcd_pmmvy_offerings_page_2026-12-05.html` | Ministry of WCD, PMMVY page — https://wcd.gov.in/offerings/pradhan-mantri-matru-vandana-yojana | PMMVY instalments |
| `pib_jsy_press_release_2019-06-21_PRID1575157.html` | PIB press release on JSY — https://pib.gov.in/PressReleasePage.aspx?PRID=1575157 | JSY LPS/HPS state list |

The protocol search index (`data/index/protocols.json`) is built from the five text-layer PDFs with
`scripts/build_protocol_index.py`. Module 6 is a scanned image PDF, so it is not searchable.
