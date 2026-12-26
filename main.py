import os, time, threading, requests, json, gc
from flask import Flask
from datetime import datetime, timezone, timedelta

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
app = Flask(__name__)
last_price = 0
last_check = "Never"
active_trade = None
trade_lock = threading.Lock()
JOURNAL_FILE = "journal_btc.json"

BASE_JOURNAL = [
    {"dir":"BUY","entry":48298.92,"exit":48828.89,"tp":48798.92,"sl":48048.92,"reason":"TP HIT BUY","pnl":529.97,"pnl_pct":1.10,"win":True,"entry_time":"2026-12-24 12:51:09","exit_time":""},
    {"dir":"BUY","entry":49208.56,"exit":49710.79,"tp":49708.56,"sl":48958.56,"reason":"TP HIT BUY","pnl":502.23,"pnl_pct":1.02,"win":True,"entry_time":"2026-12-25 01:11:32","exit_time":""},
    {"dir":"BUY","entry":49789.71,"exit":50309.20,"tp":50289.71,"sl":49539.71,"reason":"TP HIT BUY","pnl":519.49,"pnl_pct":1.04,"win":True,"entry_time":"2026-12-25 09:27:48","exit_time":""},
    {"dir":"BUY","entry":49966.01,"exit":49686.50,"tp":50466.01,"sl":49716.01,"reason":"SL HIT BUY","pnl":-279.51,"pnl_pct":-0.56,"win":False,"entry_time":"2026-12-26 00:41:53","exit_time":""},
]
BASE_STATS = {"wins":3,"losses":1,"total_pnl":1272.18,"total_pnl_pct":2.60,"tp_hits":3,"sl_hits":1}
journal = []
stats = dict(BASE_STATS)

def load_journal():
    global journal, stats
    try:
        if os.path.exists(JOURNAL_FILE):
            with open(JOURNAL_FILE, "r") as f:
                data = json.load(f)
                journal = data.get("journal", [])
                saved = data.get("stats", {})
                for k in stats:
                    if k in saved: stats[k] = saved[k]
    except Exception as e:
        print(f"LOAD FAIL {e}", flush=True)
    if len(journal) < len(BASE_JOURNAL):
        journal = list(BASE_JOURNAL)
        stats = dict(BASE_STATS)
        save_journal()
    print(f"JOURNAL READY {len(journal)} TRADES PNL {stats['total_pnl']}", flush=True)

def save_journal():
    try:
        with open(JOURNAL_FILE, "w") as f:
            json.dump({"journal": journal, "stats": stats}, f)
    except Exception as e:
        print(f"SAVE FAIL {e}", flush=True)

load_journal()

def lagos_time():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%H:%M:%S")

def lagos_datetime():
    return (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")

def send_tg(text):
    for attempt in range(3):
        try:
            r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", json={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}, timeout=12)
            if r.status_code == 200: return True
        except Exception as e:
            print(f"SEND FAIL {e}", flush=True)
        time.sleep(2)
    return False

def get_spot_price():
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT", timeout=8).json()
        return float(r["price"])
    except: pass
    try:
        r = requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=8).json()
        return float(r["data"]["amount"])
    except: pass
    return None

def ema_list(prices, window):
    k = 2 / (window + 1); out = []; e = prices[0]
    for p in prices:
        e = p * k + e * (1 - k); out.append(e)
    return out

def rsi_list(prices, window=14):
    gains, losses = [], []; out = [50.0] * len(prices)
    for i in range(1, len(prices)):
        d = prices[i] - prices[i-1]
        gains.append(max(d, 0)); losses.append(max(-d, 0))
        if i >= window:
            ag = sum(gains[-window:]) / window; al = sum(losses[-window:]) / window
            out[i] = 100.0 if al == 0 else 100 - (100 / (1 + ag/al))
    return out

def get_history():
    try:
        r = requests.get("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=5m&limit=500", timeout=15).json()
        close = [float(c[4]) for c in r]; highs = [float(c[2]) for c in r]; lows = [float(c[3]) for c in r]; vol = [float(c[5]) for c in r]
        if len(close) < 100: return None
        ema9_l = ema_list(close, 9); ema20_l = ema_list(close, 20); ema50_l = ema_list(close, 50); ema200_l = ema_list(close, 200); rsi_l = rsi_list(close, 14)
        return {"ema9":float(ema9_l[-1]),"ema20":float(ema20_l[-1]),"ema50":float(ema50_l[-1]),"ema200":float(ema200_l[-1]),"rsi":float(rsi_l[-1]),"rsi_prev":float(rsi_l[-2]),"roc":float((close[-1]-close[-10])/close[-10]*100),"fut_price":float(close[-1]),"prev_close":float(close[-2]),"low_now":float(lows[-1]),"high_now":float(highs[-1]),"vol_now":float(vol[-1]),"vol_prev":float(vol[-2]),"ema9_slope_up":ema9_l[-1]>ema9_l[-2],"ema9_slope_down":ema9_l[-1]<ema9_l[-2]}
    except Exception as e:
        print(f"HISTORY FAIL {e}", flush=True); return None
    finally:
        gc.collect()

def get_data():
    hist = get_history()
    if hist is None: return None
    spot = get_spot_price()
    if spot is None: spot = hist["fut_price"]
    premium = hist["fut_price"] - spot
    return {"price":spot,"ema9":hist["ema9"]-premium,"ema20":hist["ema20"]-premium,"ema50":hist["ema50"]-premium,"ema200":hist["ema200"]-premium,"rsi":hist["rsi"],"rsi_prev":hist["rsi_prev"],"roc":hist["roc"],"vol_now":hist["vol_now"],"vol_prev":hist["vol_prev"],"ema9_slope_up":hist["ema9_slope_up"],"ema9_slope_down":hist["ema9_slope_down"],"prev_close":hist["prev_close"],"low_now":hist["low_now"]-premium,"high_now":hist["high_now"]-premium}

def close_trade(exit_price, reason):
    global active_trade
    with trade_lock:
        if not active_trade: return
        entry = active_trade["entry"]; direction = active_trade["dir"]
        pnl = (exit_price-entry) if direction == "BUY" else (entry-exit_price)
        pnl_pct = (pnl/entry)*100; is_win = pnl > 0
        journal.append({"dir":direction,"entry":entry,"exit":exit_price,"tp":active_trade["tp"],"sl":active_trade["sl"],"reason":reason,"pnl":pnl,"pnl_pct":pnl_pct,"win":is_win,"entry_time":active_trade.get("entry_time",""),"exit_time":lagos_datetime()})
        stats["total_pnl"] += pnl; stats["total_pnl_pct"] += pnl_pct
        if is_win: stats["wins"] += 1
        else: stats["losses"] += 1
        if "TP HIT" in reason: stats["tp_hits"] += 1
        if "SL HIT" in reason: stats["sl_hits"] += 1
        save_journal()
        total = stats["wins"]+stats["losses"]; win_rate = (stats["wins"]/total*100) if total else 0
        emoji = "✅" if is_win else "❌"
        send_tg(f"{emoji} <b>{reason} {direction}</b>\n{entry:.2f} -&gt; {exit_price:.2f}\nPnL: {pnl:+.2f} ({pnl_pct:+.2f}%)\nWins: {stats['wins']} | Losses: {stats['losses']} | Win Rate: {win_rate:.1f}%\nTP Hits: {stats['tp_hits']} | SL Hits: {stats['sl_hits']}\nTotal PnL: {stats['total_pnl']:+.2f} ({stats['total_pnl_pct']:+.2f}%)\nTotal Trades: {total}")
        active_trade = None

def check_fast_loop():
    while True:
        try:
            if active_trade:
                spot = get_spot_price()
                if spot is not None:
                    if active_trade["dir"] == "BUY":
                        if spot >= active_trade["tp"]: close_trade(spot, "TP HIT BUY")
                        elif spot <= active_trade["sl"]: close_trade(spot, "SL HIT BUY")
                    else:
                        if spot <= active_trade["tp"]: close_trade(spot, "TP HIT SELL")
                        elif spot >= active_trade["sl"]: close_trade(spot, "SL HIT SELL")
            time.sleep(5)
        except Exception as e:
            print(f"FAST ERR {e}", flush=True); time.sleep(5)

def check_market():
    global last_price, last_check, active_trade
    print("V15.3 BTC 5M PULLBACK 10S STARTED", flush=True)
    while True:
        try:
            d = get_data()
            if d is None:
                time.sleep(10); continue
            price = d["price"]; ema9 = d["ema9"]; ema20 = d["ema20"]; ema50 = d["ema50"]; ema200 = d["ema200"]; rsi = d["rsi"]; roc = d["roc"]
            last_price = price; last_check = lagos_time()
            print(f"CHECK BTC {price:.2f} RSI {rsi:.1f} EMA20 {ema20:.2f}", flush=True)
            if active_trade:
                time.sleep(10); continue
            dist_20 = abs(price-ema20)/price*100
            buy_filters = [(f"1. Trend Price>EMA200 + EMA50 {ema50:.2f}", (price>ema200) and (price>ema50)),(f"2. Pullback Touched EMA20 Dist {dist_20:.3f}%", (dist_20<0.18) and (d["low_now"]<=ema20*1.001) and (price>ema20)),("3. Bounce EMA9>EMA20 + Close Up", (ema9>ema20) and d["ema9_slope_up"] and (price>d["prev_close"])),(f"4. RSI Turning Up {d['rsi_prev']:.1f} -> {rsi:.1f}", (45<rsi<62) and (rsi>d["rsi_prev"])),(f"5. MOM ROC {roc:.3f}% + Vol Building", (roc>0.02) and (d["vol_now"]>d["vol_prev"]))]
            sell_filters = [(f"1. Trend Price<EMA200 + EMA50 {ema50:.2f}", (price<ema200) and (price<ema50)),(f"2. Pullback Touched EMA20 Dist {dist_20:.3f}%", (dist_20<0.18) and (d["high_now"]>=ema20*0.999) and (price<ema20)),("3. Rejection EMA9<EMA20 + Close Down", (ema9<ema20) and d["ema9_slope_down"] and (price<d["prev_close"])),(f"4. RSI Turning Down {d['rsi_prev']:.1f} -> {rsi:.1f}", (38<rsi<55) and (rsi<d["rsi_prev"])),(f"5. MOM ROC {roc:.3f}% + Vol Building", (roc<-0.02) and (d["vol_now"]>d["vol_prev"]))]
            buy_score = sum(1 for _, ok in buy_filters if ok); sell_score = sum(1 for _, ok in sell_filters if ok)
            if buy_score == 5:
                live = get_spot_price()
                if live: price = live
                tp = price+500; sl = price-250
                details = "\n".join([f"{'✅' if ok else '❌'} {name}" for name, ok in buy_filters])
                if send_tg(f"🔁 <b>BUY 5/5 BTC PULLBACK V15.3 5M</b>\nSPOT {price:.2f}\nEntry {price:.2f}\nTP {tp:.2f} (+$500)\nSL {sl:.2f} (-$250)\n{lagos_time()} Lagos\n\n{details}\nScore {buy_score}/5"):
                    with trade_lock: active_trade = {"dir":"BUY","entry":price,"tp":tp,"sl":sl,"entry_time":lagos_datetime()}
            elif sell_score == 5:
                live = get_spot_price()
                if live: price = live
                tp = price-500; sl = price+250
                details = "\n".join([f"{'✅' if ok else '❌'} {name}" for name, ok in sell_filters])
                if send_tg(f"🔁 <b>SELL 5/5 BTC PULLBACK V15.3 5M</b>\nSPOT {price:.2f}\nEntry {price:.2f}\nTP {tp:.2f} (-$500)\nSL {sl:.2f} (+$250)\n{lagos_time()} Lagos\n\n{details}\nScore {sell_score}/5"):
                    with trade_lock: active_trade = {"dir":"SELL","entry":price,"tp":tp,"sl":sl,"entry_time":lagos_datetime()}
            time.sleep(10)
        except Exception as e:
            print(f"ERR {e}", flush=True); time.sleep(10)
        finally:
            gc.collect()

def telegram_loop():
    global last_price
    offset = 0
    while True:
        try:
            r = requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates", params={"offset":offset,"timeout":25}, timeout=30).json()
            for upd in r.get("result", []):
                offset = upd["update_id"]+1
                text = upd.get("message", {}).get("text", ""); chat = str(upd.get("message", {}).get("chat", {}).get("id", ""))
                if chat != CHAT_ID: continue
                if "/status" in text or "/start" in text:
                    t0 = time.time(); binance = get_spot_price(); t_binance = time.time()-t0
                    coinbase = bitstamp = None
                    try: coinbase = float(requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=8).json()["data"]["amount"])
                    except: pass
                    try: bitstamp = float(requests.get("https://www.bitstamp.net/api/v2/ticker/btcusd/", timeout=8).json()["last"])
                    except: pass
                    if binance: last_price = binance
                    tr = "No trade" if not active_trade else f"{active_trade['dir']} {active_trade['entry']:.2f}"
                    send_tg(f"✅ <b>BTC PRICE TEST V15.3</b>\nBinance {binance:.2f} ({t_binance:.1f}s)\nCoinbase {coinbase}\nBitstamp {bitstamp}\n{tr}\n{lagos_time()} Lagos\nSaved Trades: {len(journal)} | TP: {stats['tp_hits']} SL: {stats['sl_hits']}")
                elif "/pnl" in text or "/stats" in text:
                    total = stats["wins"]+stats["losses"]; wr = (stats["wins"]/total*100) if total else 0
                    send_tg(f"📊 <b>BTC V15 PNL STATS</b>\nWins: {stats['wins']}\nLosses: {stats['losses']}\nWin Rate: {wr:.1f}%\nTP Hits: {stats['tp_hits']}\nSL Hits: {stats['sl_hits']}\nTotal PnL: {stats['total_pnl']:+.2f} ({stats['total_pnl_pct']:+.2f}%)\nTotal Trades: {total}")
                elif "/journal" in text or "/alltrades" in text:
                    lines = [f"📓 <b>BTC V15 ALL TRADES ({len(journal)})</b>\n"]
                    for t in journal[-10:]:
                        e = "✅" if t["win"] else "❌"
                        lines.append(f"{e} {t['dir']} {t['entry']:.2f} -> {t['exit']:.2f} | {t['pnl']:+.2f} ({t['pnl_pct']:+.2f}%) | {t['reason']} | {t.get('entry_time','')}")
                    send_tg("\n".join(lines))
        except: time.sleep(3)

@app.route("/")
def home(): return f"V15.3 BTC {last_price} {last_check} Wins {stats['wins']} Losses {stats['losses']} PnL {stats['total_pnl']:.2f} Saved {len(journal)}"

threading.Thread(target=telegram_loop, daemon=True).start()
threading.Thread(target=check_market, daemon=True).start()
threading.Thread(target=check_fast_loop, daemon=True).start()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)
