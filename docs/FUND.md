# What the fund is based on

A fund of five systematic strategies on USDT perpetual futures of Binance. Each one has a fixed share of the fund, which doesn't depend on its recent results. The weights of all of them are added up coin by coin, so opposite positions cancel out, and only the net composition is held.

**The five strategies, in general terms**

- **Trend:** follows breakouts and new trends in the largest coins, with a position in bitcoin's dominance.
- **Momentum and order flow:** compares coins by their recent trend and by who is trading more aggressively, buyers or sellers.
- **Funding:** holds coins where the position is paid for, or cheap to keep, and the price agrees.
- **Market state:** short trades in bitcoin and large coins, depending on how flow, premium and open interest combine.
- **Machine learning:** an XGBoost model that ranks all the liquid coins from their prices, volume, positioning and funding, retrained every quarter.

**How it is run**

- Calculated every hour. The daily strategies are spread over the hours of the day, so that the result doesn't depend on the hour chosen.
- At most 1x of gross exposure, usually about half of that.
- Close to market neutral, but not by rule. In the research (2023 to 2026) the net exposure was +4% of the equity on average, between -9% and +17% nine hours in ten, and the beta to bitcoin was about zero.
- A long in a coin that collapses against the rest of the market is closed until the fall is over.

**What to expect.** The research results come from data that was used to design the strategies, so the live record should be worse. That is the reason for this record.
