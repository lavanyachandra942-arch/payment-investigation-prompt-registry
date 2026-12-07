# Data handling statement

The use case is the payment-investigation process in the Payment Operations unit of a Saudi bank (anonymised as
"the bank"). Real investigation requests cannot leave the bank, so the golden set is synthetic: 24 requests that
follow the real schema (SWIFT UETR / SARIE reference, amount, currency, value date, parties) and the business rules
R1-R8 encoded in schemas/investigation.py. No real client names, account numbers, IBANs, references, amounts or
staff names are used. Company names are invented, UETRs are random version-4 UUIDs (seed 17), and IBANs and account
numbers in the inputs are invented; the extractor's output schema forces account numbers to be masked to the last
four digits, and the drafter's validator rejects any reply containing a run of 10 or more digits. The cases and labels
were drafted with an AI assistant (see the declaration in README.md) and every expected output is checked
automatically against the Pydantic output schemas (tools/build_golden.py prints "24 cases written, 0 invalid").
The repository contains no API keys, and the result logs contain only synthetic text.
