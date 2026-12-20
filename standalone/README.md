# Standalone M01–M04 checkpoint
Owner scope: MVP1 only. Base PR60 8573d40dee0aebde0088d5901fb85bf38353d12c. PR62 preserved.
Branch feat/standalone-m01-m04. Shared standalone baseline not yet located; no shared branch changes.
Implementation checkpoint cbac5ceb217be0cf1d3ae00f23868d22e0c3a6e9 pushed. Verification pending; no completion claim.
## Launch
From repository root with Python 3.11: python -m pip install pytest pyyaml tzdata
Run standalone/start-M01.bat (or M02, M03, M04), then open localhost port 8811, 8812, 8813 or 8814 respectively.
Alternatively python -m standalone.tools M01 --demo prints JSON.
Paste canonical engine input JSON or leave blank for synthetic fixture. No live connection.
## Outstanding
Replace test-fixture imports with dedicated standalone demo data; improve visual interfaces beyond JSON; M04 currently preview only, manual sync/clear and ownership lifecycle outstanding. M03 retains unresolved owner rules as withheld. Verify hosted workflow and fix actual failures. Windows execution not yet verified. No live activation or main merge.
Resume by retrieving Actions runs for implementation SHA and latest branch head, then complete independent verification and remaining functionality. M05–M07 remain other owners' scope.
