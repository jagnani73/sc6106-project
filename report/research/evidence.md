# Research evidence for the report

Collected 2026-12-06 by research agents with web search and page fetches. Use only figures marked high or medium confidence, and quote them with their year. "Unverified" items must not be cited until checked in the primary source.

## Problem size

| Fact | Source key | Confidence |
| --- | --- | --- |
| Global trade-finance gap US$2.5 trillion in 2025 (same as 2023), about 10% of global trade | `adb2026tfgap` (ADB release, 15 Jan 2026, 9th Global Trade Finance Gap Survey) | High |
| Rejection rate of trade-finance applications: 41% for SMEs, 40% for large and mid-cap firms | `adb2026tfgap` | High |
| MSMEs in developing economies face a US$4 trillion finance gap (2026 edition) | `ifc2026msme` | Medium (year of the estimate from coverage) |
| Singapore 2025: 369.5k SMEs of 371.0k enterprises (99.6%); SMEs employ 2.49M of 3.60M (own calculation: 69.2%); SME value added 327.8 of 714.7 (own calculation: 45.9%) | `singstat2025sme` | High (shares are own calculations; label them) |
| Singapore B2B 2025: 54% of B2B sales on credit, average payment terms 46 days, 35% of invoices overdue, bad debts 6% | `atradius2025sg` | Medium-high (check PDF) |
| Singapore B2B 2026: about half of B2B sales on credit; around four in five companies report delayed payments; nearly one third of receivables overdue | `atradius2026sg` | High (quotes) |
| Asia 2025: overdue invoices affect 44% of B2B credit sales; bad debts about 5% | `atradius2025asia` | High |
| Coface APAC 2026: Singapore average payment delay 66.3 days vs regional 68.1 | coface via Insurance Business, 2 Sep 2026 | Medium (secondary) |
| Global factoring turnover passed EUR 4 trillion in 2025; Asia +3.2%; Singapore among double-digit growth markets | `gtr2026fci` (GTR citing FCI) | Medium (secondary) |

Gaps: no ADB regional breakdown; no official Singapore SME financing-access percentage; no numeric DSO for Singapore.

## Double financing and fraud

| Fact | Source key | Confidence |
| --- | --- | --- |
| Hin Leong owed US$3.85 billion to 23 banks (April 2020) | `reuters2020hl` | High |
| O. K. Lim convicted 10 May 2024 of cheating HSBC of USD 111,683,939 through two fraudulent discounting applications; court found the transactions "complete fabrications"; sentenced to 17.5 years | `sps2024lim` | High |
| Appeal [2026] SGHC 47 (4 Mar 2026): press says conviction upheld, sentence cut to 13.5 years | `sghc2026lim` | Unverified (confirm in judgment PDF) |
| Allegations of multiple sales of the same cargo (Hin Leong) and duplicate invoices (Zenrock) | `gtr2020banks` | Medium (allegations) |
| Agritrade: lenders exposed about US$600 million; founder charged Dec 2025; Funding Societies disbursed $8 million against invoices "later discovered to be fictitious"; former CFO sentenced to 20 years (Jan 2023) | `sps2025agri`, `gtr2020banks` | High (police facts) |
| Hontop: CIMB sought just under US$105 million; over US$468 million owed to other banks; alleged forged contracts | `gtr2020hontop` | High (as allegations) |
| ICC UK and MonetaGo estimate: double financing and similar fraud could cost up to US$5 billion a year (modelled); 2020 collapses left banks with over US$5 billion combined exposure | `gtr2022icc` | Medium (cite as estimate) |
| ZhongHuan case | none | Unverified: do not cite |

## Existing responses

| Fact | Source key | Confidence |
| --- | --- | --- |
| ABS Trade Finance Registry live 23 June 2023: banks submit hashes of trade documents to a central repository (MonetaGo) that flags duplicates; bank-only | `gtr2023tfr` | High |
| Electronic Transactions (Amendment) Act 2021 adopts UNCITRAL MLETR (with modifications); in force 19 March 2021; electronic bills of lading legally equivalent to paper | `mddi2021eta` | High (whether a plain invoice is a "transferable record": unconfirmed) |
| MAS stablecoin framework (15 Aug 2023): SGD or G10 single-currency stablecoins issued in Singapore; reserves, capital, par redemption within 5 business days | `mas2023stablecoin` | High |
| MAS expanded the scope of regulated payment services (from 4 April 2024) | `mas2024psa` | High |

## Failed blockchain trade-finance consortia (lessons for adoption)

| Fact | Source key | Confidence |
| --- | --- | --- |
| we.trade stopped operations (memo 26 May 2022) after failing to agree funding with its 12 bank and IBM shareholders | `gtr2022wetrade` | High |
| Marco Polo Network filed for insolvency (Feb 2023) after failing to get a last-minute cash injection; missed go-live dates; adoption limited to a handful of transactions | `gtr2023marcopolo` | High |
| Contour shut down (memo 27 Oct 2023, operations ended 30 Nov 2023): bank shareholders would not fund and none would lead | `gtr2023contour` | High |
| Common lessons: no lead sponsor, bank funding fatigue, slow corporate onboarding, weak network effects | derived from the three above | — |

## Literature

| Paper | Key point for us | Source key |
| --- | --- | --- |
| Guerar et al., IEEE TEM 2020 | Public-chain invoice financing; confidential data off-chain with on-chain hash | `guerar2020fraud` |
| Mohammadzadeh et al., IEEE Access 2021 | Public-blockchain invoice factoring registry against double factoring; one transaction and one key-value storage per factoring | `mohammadzadeh2021invoice` |
| Gross et al., BCCA 2024 | STRIDE threat analysis of blockchain invoice factoring: 40 threats; admin and member nodes most severe | `gross2024threat` |
| Chod et al., Management Science 2020 | Blockchain makes transactions cheaply verifiable, which improves financing terms | `chod2020financing` |
| Ioannou and Demirel, JBFT 2022 | Critical review: success needs cooperation, data quality and legal reform | `ioannou2022blockchain` |
| Caldarelli and Ellul, Applied Sciences 2021 | The oracle problem ("garbage in") | `caldarelli2021oracle` |
| Bi and Xu, FRL 2026 | Empirical; abstract not read: do not cite findings until read | `bi2026blockchain` |

## Baselines for evaluation

| Fact | Source key | Confidence |
| --- | --- | --- |
| Singapore invoice financing advances 70–90% of invoice value; funding within 24–48 hours after approval | `lendela2026` (broker, marketing) | Low-medium |
| Bank example: rates from 0.7% per month, up to 80% advance, terms up to 120 days | `gxs` (bank product page) | Medium |
| Ethereum mainnet gas on 6 Dec 2026 about 0.29 gwei; ETH about US$1,426 | `etherscanGas` | High (snapshot) |
| Median transaction cost 6 Dec 2026: Ethereum US$0.0549, Base and Arbitrum US$0.0014 | `growthepie` | High (snapshot) |
| No credible figure found for lenders' manual duplicate-check cost or time | — | State the gap |

## Standards and protocol

| Item | Source key |
| --- | --- |
| ERC-20 token standard (Final) | `erc20` |
| ERC-721 NFT standard (Final) | `erc721` |
| EIP-1559 fee market (Final) | `eip1559` |
| EIP-7825 transaction gas limit cap 2^24 (Final) | `eip7825` |
| EIP-8037 state creation gas cost increase: 1,530 gas per state byte; Last Call at access | `eip8037` |
| System Usability Scale (Brooke 1996; publisher and pages from memory, verify) | `brooke1996` |
| TAM (Davis 1989) | `davis1989` |
