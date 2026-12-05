#!/usr/bin/env bash
# Download the public protocol documents cited by the rules (see data/protocols/SOURCES.md).
set -euo pipefail
cd "$(dirname "$0")/../data/protocols"
get() { [ -s "$1" ] && { echo "have $1"; return; }; echo "get  $1"; curl -fsSL -A "Mozilla/5.0" -o "$1" "$2"; }
get mohfw_sba_guidelines_anc_skilled_attendance_2010.pdf "https://nhm.gov.in/images/pdf/programmes/maternal-health/guidelines/sba_guidelines_for_skilled_attendance_at_birth.pdf"
get asha_module6_skills_that_save_lives_nhsrc.pdf "https://www.nhsrcindia.org/sites/default/files/2021-05/Skills%20that%20Save%20Lives%20ASHA%20Module%206%20English.pdf"
get asha_induction_module_english.pdf "https://nhm.gov.in/images/pdf/communitisation/asha/ASHA_Induction_Module_English.pdf"
get mcp_card_english_nhm.pdf "https://nhm.gov.in/New_Updates_2018/NHM_Components/Immunization/Guildelines_for_immunization/MCP_Card_English_version.pdf"
get jssk_dietary_norms_operational_guidelines_2018.pdf "https://nhm.gov.in/New_Updates_2018/NHM_Components/RMNCHA/MH/Guidelines/JSSK_Final_English.pdf"
get pib_pmmvy_backgrounder_2025-08-24.pdf "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/aug/doc2025825619601.pdf"
get wcd_pmmvy_offerings_page_2026-12-05.html "https://wcd.gov.in/offerings/pradhan-mantri-matru-vandana-yojana"
get pib_jsy_press_release_2019-06-21_PRID1575157.html "https://pib.gov.in/PressReleasePage.aspx?PRID=1575157"
