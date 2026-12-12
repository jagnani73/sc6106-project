# InvoiceChain: speaker script

Presentation on Monday 14 December 2026. The slides are in the deck "InvoiceChain: Presentation". The live demonstration follows `demo-runbook.md` in this folder.

**Assumption:** the slot is 10 minutes. About 5 minutes go to the slides and about 5 minutes go to the live demonstration. Confirm the slot length before the class. If the slot is different, change the demonstration first (see "If time runs short" in `demo-runbook.md`).

## How to read this script

- Text in a quotation block is spoken. Read it as written. Numbers are written in words.
- Text in square brackets is a delivery note for the presenters. Do not read it aloud.
- The speaker notes of each slide hold the same spoken text and the same delivery notes.
- Each slide shows a target time, the word count, the estimated time and the running total.

## Timing

The estimate uses 130 spoken words per minute. Word counts exclude the delivery notes. The running total includes the live demonstration, which is planned at 4:40.

| Slide | Title on the slide | Target | Words | Estimated | Running total |
| --- | --- | --- | --- | --- | --- |
| 1 | InvoiceChain: Invoice Financing Without Double Financing | 0:15 | 28 | 0:13 | 0:13 |
| 2 | Small suppliers wait to be paid, and financing is scarce. | 0:30 | 59 | 0:27 | 0:40 |
| 3 | Lenders cannot see an invoice pledged to their rivals. | 0:35 | 79 | 0:36 | 1:17 |
| 4 | A public chain fills the gaps in existing controls. | 0:30 | 66 | 0:30 | 1:47 |
| 5 | The normal path takes seven signed transactions. | 0:30 | 65 | 0:30 | 2:17 |
| 6 | Users sign every change, and our server only reads the chain. | 0:25 | 58 | 0:27 | 2:44 |
| 7 | Two keys block exact duplicates, and buyers confirm each debt. | 0:35 | 80 | 0:37 | 3:21 |
| 8 | We now demonstrate one invoice on Sepolia. | 0:10 | 18 | 0:08 | 3:29 |
| – | Live demonstration (`demo-runbook.md`) | 4:40 | – | 4:40 | 8:09 |
| 9 | We tested the contracts, the API and the pages. | 0:35 | 72 | 0:33 | 8:42 |
| 10 | We met most indicators; three limits remain. | 0:30 | 62 | 0:29 | 9:11 |
| 11 | We plan five next steps. | 0:20 | 47 | 0:22 | 9:33 |
| – | Buffer for switching between the slides and the browser | 0:25 | – | 0:27 | 10:00 |

The spoken slides take 634 words, about 4:53. With the demonstration, the estimate is 9:33. The remaining time is a buffer for the switch to the browser and back.

Slides 12 and 13 are the references. Slides 14 to 17 are the backup screenshots for a failed demonstration (Fallback B in `demo-runbook.md`).

## Hand-over points

Three presenters can split the talk at the natural points below. The team decides who speaks each part.

- **Hand-over point 1:** after slide 4. The problem ends and the solution starts.
- **Hand-over point 2:** after slide 7. The design ends and the demonstration starts.
- **Hand-over point 3:** after the live demonstration, before slide 9. The results start.

Use any two of the three points for three presenters.

## Script

### Slide 1. InvoiceChain: Invoice Financing Without Double Financing

Target 0:15 · 28 words · estimated 0:13 · running total 0:13

> We are presenting InvoiceChain, a decentralised application for invoice financing on the Ethereum Sepolia test network. We will explain the problem, demonstrate the system and report our results.

[Click to the next slide.]

### Slide 2. Small suppliers wait to be paid, and financing is scarce.

Target 0:30 · 59 words · estimated 0:27 · running total 0:40

> Small and medium-sized enterprises sell to larger buyers on credit and wait weeks for payment. In twenty twenty-five, ninety-nine point six per cent of enterprises in Singapore were SMEs, and around four in five companies there report delayed business-to-business payments. The Asian Development Bank estimates the global trade-finance gap for that year at two point five trillion US dollars.

[Click to the next slide.]

### Slide 3. Lenders cannot see an invoice pledged to their rivals.

Target 0:35 · 79 words · estimated 0:36 · running total 1:17

> In double financing, a supplier pledges one invoice to several lenders. Each lender sees only its own book, so no lender can detect it. When Hin Leong Trading failed in twenty twenty, it owed three point eight five billion US dollars to twenty-three banks. In the Agritrade case, a non-bank platform funded fictitious invoices. An ICC United Kingdom paper estimates up to five billion US dollars a year in such losses, but this figure is only a model estimate.

[Click to the next slide.]

### Slide 4. A public chain fills the gaps in existing controls.

Target 0:30 · 66 words · estimated 0:30 · running total 1:47

> Singapore banks launched a shared Trade Finance Registry in twenty twenty-three. It flags duplicate documents, but it covers banks only, records no ownership and depends on one central operator. Bank consortia such as we.trade, Marco Polo and Contour closed when their shareholders stopped funding them. A public blockchain gives every lender one neutral registry that no consortium must fund, and it records ownership and payment together.

[Hand-over point 1: the next speaker can take over here.]
[Click to the next slide.]

### Slide 5. The normal path takes seven signed transactions.

Target 0:30 · 65 words · estimated 0:30 · running total 2:17

> InvoiceChain has four roles. The verifier links each company wallet to its Unique Entity Number. The supplier registers an invoice, and the buyer confirms or rejects it. The supplier then lists the confirmed invoice, and a financier funds it. The supplier receives the ask price less a fee in the same transaction. By the due date, the buyer repays the face value to the financier.

[Point along the swimlanes from left to right while you speak.]
[Click to the next slide.]

### Slide 6. Users sign every change, and our server only reads the chain.

Target 0:25 · 58 words · estimated 0:27 · running total 2:44

> Users sign every state change in MetaMask and send it to Sepolia directly. Our Flask server never holds a key. It reads receipts and contract logs, and it keeps an off-chain copy in PostgreSQL. Documents and invoice numbers stay off-chain, and the registry stores only their hashes, so anyone with the document can check it against the chain.

[Click to the next slide.]

### Slide 7. Two keys block exact duplicates, and buyers confirm each debt.

Target 0:35 · 80 words · estimated 0:37 · running total 3:21

> The registry records each invoice as an ERC seven twenty-one token and computes two keys from verified company identifiers: one from the supplier, the buyer and the invoice number, and one from the supplier and the document. Each key can back only one live invoice. The buyer confirmation stops a forged invoice with a new number, unless the buyer colludes. Further controls fix the market link once, cap the funding price, block reentrancy and keep repayment open during a pause.

[Hand-over point 2: the next speaker can take over here.]
[Click to the next slide.]

### Slide 8. We now demonstrate one invoice on Sepolia.

Target 0:10 · 18 words · estimated 0:08 · running total 3:29

> We will now take one invoice through this lifecycle on Sepolia, with one MetaMask account for each role.

[Switch to the browser. Leave slide 8 on the second screen if you have one: it shows the six steps.]

### Live demonstration

Target 4:40 · running total 8:09

[Follow `demo-runbook.md`. It holds the steps, the timings and the lines to say. If the demonstration fails, use Fallback A or Fallback B in the runbook.]

[Hand-over point 3: the next speaker can take over at slide 9.]

### Slide 9. We tested the contracts, the API and the pages.

Target 0:35 · 72 words · estimated 0:33 · running total 8:42

> Forty-seven contract tests and one hundred and twenty-six API and script tests pass, and continuous integration runs them on every push to the main branch. All sixteen fraud and failure scenarios pass. Three rounds of browser tests found interface defects, and we fixed each one. At mainnet prices, one lifecycle costs about thirty-one US cents under the old gas schedule, and at most one point one nine US dollars under EIP eighty thirty-seven, which Sepolia applies.

[Click to the next slide.]

### Slide 10. We met most indicators; three limits remain.

Target 0:30 · 62 words · estimated 0:29 · running total 9:11

> Against our indicators, the system rejected every exact duplicate, financed no unconfirmed invoice and paid the supplier in the same transaction as the funding. The cost target of one US dollar holds only under the old gas schedule. Three limits remain: a trusted verifier, public amounts and the lack of a user study. A real service would also need a regulated stablecoin.

[Click to the next slide.]

### Slide 11. We plan five next steps.

Target 0:20 · 47 words · estimated 0:22 · running total 9:33

> Our next steps are a user study with SMEs, buyers and lenders, a multi-signature verifier with checks against the ACRA register, settlement in a regulated stablecoin on a layer-two network, less storage per invoice, and privacy for amounts and trading partners. Thank you. We welcome your questions.

[Stay on this slide for questions. Go to slides 12 and 13 only if someone asks for a source.]

## Facts for questions

Each answer below comes from the technical report (`report/main.pdf`). Do not quote numbers that are not in the report. The answers are spoken, so their numbers are in words.

- **Why not a normal database?**
  > Rival lenders must agree on one record that nobody can edit outside its rules. Bank consortia that tried a shared ledger closed when their shareholders stopped funding them.
- **What stops a supplier with a new invoice number?**
  > The registry catches exact duplicates only. The buyer must confirm each invoice on-chain before anyone can list it, so a forged invoice fails unless the buyer colludes. Collusion is then traceable to two verified companies.
- **What does one lifecycle cost?**
  > At mainnet prices of the sixth of December twenty twenty-six, one lifecycle costs about thirty-one US cents under the old gas schedule, and at most one point one nine US dollars under EIP eighty thirty-seven. On Base or Arbitrum One, the median transaction on that day cost about fourteen hundredths of a US cent.
- **Where is the private data?**
  > Documents, invoice numbers and contact emails stay in our database. Only the hashes of the documents and the invoice numbers go on-chain. Amounts, due dates and company names are public.
- **Who can block a company?**
  > The verifier can register and suspend companies, but it cannot move invoices or funds. A production system would use a multi-signature wallet and check each company number against the ACRA register.
- **Is the token legally an invoice?**
  > That is not yet certain. The Electronic Transactions Act recognises electronic transferable records, but a plain trade invoice may not qualify. The legal assignment of the debt still needs an agreement off-chain.
