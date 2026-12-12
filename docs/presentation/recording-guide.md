# Recording guide: silent screen clips for the video

The video follows `script.md`: slides 1 to 8, the live demonstration on Sepolia, then slides 9 to 11. You record only the demonstration, without sound, as six short clips or as one continuous recording. The final video used one continuous recording. The slides are built from the deck's PDF. A cloned voice reads the script over all parts afterwards (`script.md` for the slides, the lines in "Narration" below for the demonstration).

Record on the public app, https://sc6106-invoicechain.onrender.com. Use the invoice `INV-2026-004` (spare: `INV-2026-005`). Invoices 001 to 003 are already used, and their keys stay taken. `scripts/make_demo_invoice.py` makes more.

## Before you record

### Files

1. Make a folder `Project/video/raw/` for the clips. The repository ignores `video/`, so the clips are never committed.
2. Download the deck from the artifact as PDF. Save it as `Project/video/slides.pdf`.

### Recorder

- Use the Windows Snipping Tool (Record) or OBS Studio.
- Record the full screen, not one window. MetaMask opens its own window, and a window capture misses it.
- Use 1920 by 1080, 30 frames per second.
- Turn the microphone and the system sound off. The clips must be silent.

### Screen

- Turn on Do not disturb in Windows, and close chat apps.
- Use a Chrome profile that has only MetaMask. A password manager or a writing extension draws icons in the form fields.
- Maximise Chrome. Hide the bookmarks bar (Ctrl+Shift+B). Set the page zoom to 110%.
- Keep one tab open, on the app.
- Open the app five minutes before you start. A free Render service sleeps, and the first load takes about a minute.

### MetaMask

- Name the accounts so the video reads clearly: "Supplier – Acme", "Buyer – Global Retail", "Financier – Lion City" and "Verifier".
- Select the Sepolia network.
- MetaMask marks the site as malicious and asks you to acknowledge the risk at each connection, sign-in and transaction. The narration explains this once. Tick the box and continue each time.

### Switching roles

Switch roles between clips, with the recorder stopped:

1. Click "Sign out" in the app.
2. Select the next account in MetaMask.
3. Click "Connect wallet", select that one account, and sign.
4. Open the role's page.

Each clip then starts already signed in, on the right page.

## How to record each clip

- Start the recording, keep still for 2 seconds, then begin.
- Move the mouse slowly. Hold it for about 2 seconds on what the narration talks about: a status, an amount, a message.
- In each MetaMask window, wait about 2 seconds before you click Confirm, so the request can be read.
- After each transaction, wait for the green "confirmed" message and the new status, then keep still for 2 seconds and stop.
- Do not hurry. Waits are cut or sped up later; a rushed click cannot be slowed down.

If something goes wrong before you confirm a transaction, stop and record that clip again. If a transaction is already confirmed, keep going: its effect stays on-chain, and the bad part is cut in the edit.

## The clips

| Clip | Role | Page | Shows | Narration length |
| --- | --- | --- | --- | --- |
| `01-register.mp4` | Supplier | `/supplier` | Register the invoice, then the refused duplicate | about 35 s |
| `02-confirm.mp4` | Buyer | `/buyer` | Confirm the invoice | about 15 s |
| `03-list.mp4` | Supplier | `/supplier` | List it at 4,200 | about 20 s |
| `04-fund.mp4` | Financier | `/financier` | Fund it in one confirmation | about 20 s |
| `05-invoice-page.mp4` | Any | the invoice page | Timeline, Etherscan, document check | about 20 s |
| `06-repay.mp4` | Buyer | `/buyer` | Repay it in one confirmation | about 15 s |

### 01-register (supplier)

1. Open "New invoice" if it is closed.
2. Fill in:
   - Buyer: Global Retail Pte Ltd
   - Invoice number: `INV-2026-004`
   - Amount: `4250`
   - Issue date: 6 Dec 2026
   - Due date: 4 Feb 2027
   - Document: `Project/docs/demo/INV-2026-004.pdf`
3. Click "Save and register on-chain". Confirm in MetaMask.
4. Wait for "confirmed". The row shows pending, with a token number. Note the number (`#N`).
5. Wait 15 seconds, so the public nodes see the new block.
6. Fill in the form again, with the invoice number `INV 2026 004` (spaces, no hyphens), and attach the same PDF.
7. Click "Save and register on-chain". The page refuses with "This invoice number already backs invoice #N…", and MetaMask does not open. Hold on the message for 3 seconds.

If MetaMask opens a prompt for the copy, click Reject, wait 15 seconds and try step 7 again. A draft row `INV 2026 004` then stays in the list. Delete it after the recording.

### 02-confirm (buyer)

1. Find `INV-2026-004`. Click "View document" and close the tab again.
2. Click "Confirm" and accept the question. Confirm in MetaMask.
3. Wait for the status "confirmed".

### 03-list (supplier)

1. On the row of `INV-2026-004`, click "List".
2. Enter the ask price `4200`. Hold on the preview for 3 seconds: the discount, the yield and the fee.
3. Click "List on the market". Confirm in MetaMask.
4. Wait for the status "listed".

### 04-fund (financier)

1. In the marketplace, find token `#N` (face value 4,250.00, ask price 4,200.00). Click "Fund".
2. Hold on the review for 3 seconds. It says the wallet asks once.
3. Click "Fund invoice". MetaMask shows one confirmation for both calls. Wait 2 seconds, then confirm.
4. Wait for "confirmed" and the invoice in the portfolio.

### 05-invoice-page (any role)

1. Click the token link `#N`.
2. Scroll slowly to the timeline. Hold for 3 seconds.
3. Click one transaction link. Etherscan opens in a new tab. Hold for 3 seconds, then close the tab.
4. Click "Verify document". Hold on the match for 3 seconds.

### 06-repay (buyer)

1. On the row of `INV-2026-004`, click "Repay".
2. Hold on the review for 3 seconds: the face value, the payee and no fee.
3. Confirm, then confirm once in MetaMask.
4. Wait for the status "repaid".

## Narration for the clips

These lines are read over the clips. They follow the formal register of `script.md`.

1. **Register.** "We now sign in as the supplier and register an invoice for four thousand two hundred and fifty tSGD. Our server keeps the document off-chain, and the registry receives only its hashes. The supplier then tries to register the same invoice again, with spaces in place of the hyphens. Our server removes the separators before it computes the key, so it refuses the copy before any gas is spent."
2. **Confirm.** "The buyer checks the document and confirms the debt from its own wallet. Without this confirmation, nobody can list the invoice."
3. **List.** "The supplier offers the invoice at four thousand two hundred tSGD, below its face value. The dialog shows the discount, the yield and the platform fee before the wallet opens."
4. **Fund.** "The financier reviews the payment and confirms it once. In one transaction, the wallet approves the amount and pays it: the supplier receives the ask price less the fee, and the invoice token moves to the financier."
5. **Invoice page.** "The invoice page rebuilds this history from contract events. Each line links to its transaction on Etherscan, and the browser checks the document against the hash in the registry."
6. **Repay.** "The buyer repays the face value. The contract pays the current holder of the invoice token, so the buyer does not need to know who financed the invoice."
7. **The warning (over clip 1, at the first MetaMask window).** "MetaMask flags new sites on this free hosting domain as unsafe. This is a false alarm, and the app uses only Sepolia test funds."

## After you record

1. Check that the recording and `Project/video/slides.pdf` exist.
2. Close the screen recorder. The voice model needs about 3.5 GB of the 8 GB GPU, and a recorder can hold the rest.
3. Ask for the edit. The cloned voice reads the slide script and the narration. The edit keeps the whole demonstration in order: it plays waits and sign-ins faster, with a speed badge, and cuts nothing. It exports one MP4 of at most ten minutes, with burned-in captions and an SRT file.
4. Watch it, then upload it (for example, YouTube "Unlisted" or Google Drive with link access) and email the link before 6:30 pm on Monday 14 December.
