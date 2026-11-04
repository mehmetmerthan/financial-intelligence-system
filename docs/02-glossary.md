# Glossary

> Plain-language definitions for the owner and for every AI that works on this project. The Turkish column is for the owner.

## 1. Company concepts ↔ code names

| Concept | Code name | Meaning | Türkçe |
|---|---|---|---|
| Board | `owner` | The human owner: sets the mandate and limits, approves changes | Yönetim kurulu (proje sahibi) |
| Mandate | `config/mandate.yaml` | Standing order from the board: goal, risk profile, limits | Görev emri |
| Department | `departments/<name>/` | A business unit with its own agents and logic | Departman |
| Desk | sub-unit of a department | A team inside a department answering one question | Masa |
| Agent | `departments/<dept>/agents/<name>.yaml` | An AI employee: config + prompt + output schema | Ajan (yapay zekâ çalışanı) |
| Service | `services/<name>/` | Code used by agents (Finviz gateway, database, memory) | Servis |
| Board (message board) | `core/board.py` | Shared store of typed messages; how units communicate | Ortak pano |
| Run | `run_id` | One execution of the daily process | Çalıştırma |
| Candidate | `Candidate` | A stock selected by screening for analysis | Aday hisse |
| Assessment | `Assessment` | The news analyst's fixed-format evaluation of one candidate | Değerlendirme |
| Prediction | `Prediction` | A CEO pick with direction, conviction and horizon | Tahmin |
| Baseline | `Baseline` | A comparison group (random picks, all candidates, SPY) | Kıyas grubu |
| Outcome | `Outcome` | The measured result of a prediction after N sessions | Sonuç |
| Trade outcome | `trade_outcomes` | The primary measure (D51): a pick as the long trade from the next session's open, sold at the trade plan's stop, target or horizon close, after costs | İşlem sonucu |
| Trade plan / exit rule | `config/mandate.yaml` `trade_plan`, `config/measurement.yaml` | When a measured trade is sold: a stop and a target in percent of the entry open, else the close after the horizon | İşlem planı / çıkış kuralı |
| Scorecard | weekly report | Measured performance of the system and each agent | Karne |
| Memory brief | `services/memory` | Short summary of relevant history prepared before a decision | Hafıza brifi |
| Thesis file | later versions | Full case for a position: catalyst, entry, stop, target, invalidation | Tez dosyası |
| Fast path / full path | risk workflow | Quick approval for risk-reducing actions / full chain for risk-increasing ones | Hızlı yol / tam yol |
| Red / yellow / green | watcher alerts | Thesis broken / unclear / noise | Kırmızı / sarı / yeşil |
| Shadow mode | strategy | Running a new screen in parallel without money to measure it | Gölge mod |
| Gate | roadmap | A checkpoint that needs measured results and owner approval | Geçiş kapısı |

## 2. Finance terms

| Term | Meaning | Türkçe |
|---|---|---|
| Catalyst | An event that can move a stock: earnings, FDA decision, contract, acquisition | Katalizör (tetikleyici olay) |
| Market cap | Share price × shares outstanding; the company's market value | Piyasa değeri |
| Small / micro / nano cap | Roughly $300M–2B / $50M–300M / under $50M market value | Küçük / mikro / nano şirket |
| Float | Shares that can actually be traded (excluding insiders' holdings) | Halka açık (dolaşımdaki) hisse |
| Short interest / short float | Shares sold short; as a share of the float | Açığa satış miktarı / oranı |
| Short squeeze | Short sellers rushing to buy back, pushing the price up fast | Açığa satış sıkışması |
| Volume / average volume | Shares traded per day / its usual level | İşlem hacmi / ortalama hacim |
| Relative volume | Today's volume divided by the usual volume (adjusted for time of day) | Göreceli hacim |
| Liquidity | How easily you can buy or sell without moving the price | Likidite |
| Spread | Gap between the best buy and sell price; a cost of trading | Alış-satış makası |
| Slippage | Getting a worse price than expected when the order executes | Fiyat kayması |
| Gap | Opening far from the previous close, usually after news | Boşluklu açılış |
| Pre-market / regular session / after-hours | Trading before 09:30 / 09:30–16:00 / after 16:00 New York time | Seans öncesi / normal seans / seans sonrası |
| Earnings (report) | Quarterly results: revenue, profit; compared with expectations | Bilanço (çeyrek sonuçları) |
| EPS | Earnings per share | Hisse başı kâr |
| Earnings surprise | Results clearly above or below what analysts expected | Bilanço sürprizi |
| FDA decision | US drug approval decision; can make or break a small biotech | FDA kararı (ilaç onayı) |
| Analyst rating / target price | Brokers' recommendation and expected price | Analist notu / hedef fiyat |
| Insider trading (legal) | Executives and directors buying or selling their own company's shares; reported on Form 4 | İçeriden (yönetici) alım-satımı |
| 8-K | SEC filing announcing an important event | Önemli olay bildirimi |
| Dilution | Issuing new shares, which lowers each existing share's value; common after small-cap rallies | Sulandırma (yeni hisse ihracı) |
| Pump and dump | Promoters inflate a stock with hype, then sell to late buyers | Pompalayıp boşaltma (manipülasyon) |
| Penny stock | Very low-priced stock (usually under $1–5), prone to manipulation | Çok düşük fiyatlı hisse |
| Delisting risk | Risk of removal from the exchange (e.g. price under $1 for too long) | Borsadan çıkarılma riski |
| SPAC / shell company | A company with no real business, created to merge with another | Boş çek / kabuk şirket |
| ETF | A fund that trades like a stock (e.g. SPY tracks the S&P 500) | Borsa yatırım fonu |
| SPY | ETF tracking the S&P 500; our market benchmark | Piyasa kıyas ölçütü |
| Long / short | Profit if the price rises / falls | Alış yönlü / açığa satış yönlü |
| Swing trading | Holding positions for days to weeks | Birkaç gün–hafta tutulan işlem |
| Paper trading | Simulated trading with fake money | Sanal parayla işlem |
| Stop-loss | Order that exits automatically at a set loss level | Zarar durdurma |
| Position sizing | Deciding how much to buy, usually from the stop distance and risk per trade | Pozisyon büyüklüğü |
| Expectancy | Average result per trade (win rate × average win − loss rate × average loss) | Beklenen getiri |
| Drawdown | Fall from a peak in account value | Tepeden düşüş |
| Excess return | Return minus the benchmark's return over the same period | Kıyasa göre fazla getiri |
| Gross / net return | Before / after trading costs (spread and slippage, both ways) | Brüt / net getiri |
| Survivorship bias | Results look better when names that collapsed or were delisted drop out of the averages | Hayatta kalma yanılgısı |
| Take-profit (target) | Order that exits automatically at a set gain level | Kâr al (hedef) |
| Open-based return | Return from the open of the entry session (instead of its close) to the same exit close (D47) | Açılış bazlı getiri |
| Day-1 move | The entry session's move from its open to its close; open-based return = day-1 move combined with the close-to-close return | 1. gün hareketi |
| Press release / wire | The company's own announcement, distributed through a press-release wire (GlobeNewswire, Business Wire, PR Newswire, …) | Basın bülteni / bülten servisi |
| News event | Several headlines that report the same development (the release, a news story, a commentary); one full text is read per event (D46) | Haber olayı |
| Boilerplate | Standard text in every release (safe-harbour statement, "about the company", contacts), removed before the analyst reads it | Kalıp metin |
| Stock split / reverse split | More (or fewer) shares at a proportionally lower (higher) price; a return across a split must be adjusted | Hisse bölünmesi / ters bölünme |
| Cross-check | Comparing the same close from two sources (Finviz and Alpaca) and flagging a difference | Çapraz kontrol |
| Calibration | Whether stated confidence matches reality (do "5/5" calls work more often than "2/5"?) | Güven tutarlılığı |
| Look-ahead (hindsight) bias | Using information that was not available at decision time | Sonradan bilme yanılgısı |
| Benchmark / baseline | What a result is compared with | Kıyas ölçütü |
