"""
Gold pullback signal -> Telegram.
Savdo OCHMAYDI. Faqat signal yuboradi.

Mantiq: H1 trend filtri (EMA50/EMA200) + M15 EMA20 pullback + RSI filtri + ATR asosida SL/TP.
Ma'lumot: Yahoo Finance (default GC=F, COMEX oltin fyucherslari).
DIQQAT: fyuchers narxi broker XAUUSD spot narxidan bir necha dollarga farq qiladi,
shuning uchun SL/TP masofalariga (dollarda) tayaning, mutlaq darajalarga emas.
"""
import os
import sys
import requests
import pandas as pd
import yfinance as yf

TICKER = os.getenv("TICKER", "GC=F")
TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

TREND_FAST, TREND_SLOW = 50, 200
PULLBACK_EMA = 20
RSI_PERIOD, ATR_PERIOD = 14, 14
RSI_MAX_BUY, RSI_MIN_SELL = 70, 30
SL_ATR_MULT = 1.5
TP1_RR, TP2_RR = 1.0, 2.0
START_UTC, END_UTC = 7, 20  # faqat shu soatlarda signal (UTC)
STATE_FILE = "last_signal.txt"


def load(interval, period, minutes):
    df = yf.download(TICKER, period=period, interval=interval,
                     progress=False, auto_adjust=False)
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    now = pd.Timestamp.now(tz="UTC")
    # faqat yopilgan shamlar
    return df[df.index + pd.Timedelta(minutes=minutes) <= now]


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rsi(close, n):
    d = close.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def atr(df, n):
    pc = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"],
                    (df["High"] - pc).abs(),
                    (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def send(text):
    if not TOKEN or not CHAT_ID:
        print("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID sozlanmagan.\n" + text)
        return
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHAT_ID, "text": text}, timeout=20)
    print("Telegram:", r.status_code, r.text[:200])


def main():
    now = pd.Timestamp.now(tz="UTC")
    if not (START_UTC <= now.hour < END_UTC) or now.weekday() >= 5:
        print("Sessiyadan tashqari.")
        return

    m15 = load("15m", "5d", 15)
    h1 = load("1h", "60d", 60)
    if m15 is None or h1 is None or len(m15) < 50 or len(h1) < TREND_SLOW + 5:
        print("Ma'lumot yetarli emas.")
        return

    last_close_time = m15.index[-1] + pd.Timedelta(minutes=15)
    if now - last_close_time > pd.Timedelta(minutes=25):
        print("Ma'lumot eskirgan (bozor yopiq bo'lishi mumkin).")
        return

    bar_id = str(m15.index[-1])
    if os.path.exists(STATE_FILE) and open(STATE_FILE).read().strip() == bar_id:
        print("Bu sham uchun signal allaqachon tekshirilgan.")
        return

    fast = ema(h1["Close"], TREND_FAST).iloc[-1]
    slow = ema(h1["Close"], TREND_SLOW).iloc[-1]
    pull = ema(m15["Close"], PULLBACK_EMA).iloc[-1]
    r = rsi(m15["Close"], RSI_PERIOD).iloc[-1]
    a = atr(m15, ATR_PERIOD).iloc[-1]

    c1 = m15.iloc[-1]
    c2 = m15.iloc[-2]
    o, h, l, c = c1["Open"], c1["High"], c1["Low"], c1["Close"]
    age = (now - last_close_time).total_seconds() / 60
    print(f"Narx: {c:.2f} | sham: {last_close_time} | {age:.0f} daqiqa oldin")
    print(f"H1 trend: {'BUY' if fast > slow else 'SELL'} | RSI: {r:.1f}")
    print(f"EMA20: {pull:.2f}")
    if fast > slow:
        print("tegdi:", l <= pull, "| EMA ustida:", c > pull,
              "| yashil:", c > o, "| yorib o'tdi:", c > c2["High"])
    else:
        print("tegdi:", h >= pull, "| EMA ostida:", c < pull,
              "| qizil:", c < o, "| yorib o'tdi:", c < c2["Low"])
    side = None
    if fast > slow and l <= pull and c > pull and c > o and c > c2["High"] and r < RSI_MAX_BUY:
        side = "BUY"
    elif fast < slow and h >= pull and c < pull and c < o and c < c2["Low"] and r > RSI_MIN_SELL:
        side = "SELL"

    # shu sham tekshirilgani haqida belgi qo'yamiz (signal bo'lsa ham, bo'lmasa ham)
    with open(STATE_FILE, "w") as f:
        f.write(bar_id)

    if side is None:
        print("Signal yo'q.")
        return

    sl_d = a * SL_ATR_MULT
    sign = 1 if side == "BUY" else -1
    sl = c - sign * sl_d
    tp1 = c + sign * sl_d * TP1_RR
    tp2 = c + sign * sl_d * TP2_RR

    msg = (
        f"XAUUSD {side} (M15)\n"
        f"Sham yopilishi ({TICKER}): {c:.2f}\n"
        f"SL masofasi: {sl_d:.2f}$  ->  {sl:.2f}\n"
        f"TP1 ({TP1_RR:g}R): {sl_d * TP1_RR:.2f}$  ->  {tp1:.2f}\n"
        f"TP2 ({TP2_RR:g}R): {sl_d * TP2_RR:.2f}$  ->  {tp2:.2f}\n"
        f"RSI: {r:.1f}\n\n"
        f"Brokeringizdagi joriy narxdan shu MASOFALARNI qo'llang. "
        f"Kirishdan oldin grafikni tekshiring. Moliyaviy maslahat emas."
    )
    send(msg)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Xato:", e)
        sys.exit(1)
