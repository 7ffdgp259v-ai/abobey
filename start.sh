#!/bin/bash
# Abobey'ni MacBook'da ishga tushirish. Terminalda:  bash start.sh
# Token faqat shu kompyuterdagi .env faylida saqlanadi (boshqa hech qayerga yuborilmaydi).
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 topilmadi. Ekranda chiqqan oynada 'Install' ni bosing, o'rnatilgach 'bash start.sh' ni qayta yozing."
  xcode-select --install 2>/dev/null
  exit 1
fi

# GitHub'ga ulangan bo'lsa: eng so'nggi versiyani oladi (merge qilingan o'zgarishlar)
pull_updates() {
  [ -d .git ] && command -v git >/dev/null 2>&1 || return 0
  if git pull --ff-only --quiet 2>/dev/null; then
    echo "GitHub: eng so'nggi versiya ($(git log -1 --format='%h %s' 2>/dev/null))."
  else
    echo "GitHub'dan yangilab bo'lmadi (internet yoki ruxsat). Mavjud versiya bilan davom etamiz."
  fi
}
pull_updates

[ -f config.json ] || cp config.example.json config.json
umask 077
PY=python3

# Ixtiyoriy: yangiliklarni Claude bilan tahlil qilish.  bash start.sh --claude
if [ "$1" = "--claude" ] && ! grep -q "^ANTHROPIC_API_KEY=" .env 2>/dev/null; then
  echo "Anthropic API kalitini joylashtiring (console.anthropic.com > API Keys) va Enter bosing."
  echo "(Ekranda ko'rinmaydi. Bekor qilish: shunchaki Enter.)"
  read -r -s AKEY || exit 1
  echo
  AKEY="$(printf '%s' "$AKEY" | tr -d '[:space:]')"
  if [ -n "$AKEY" ]; then
    grep -v "^ANTHROPIC_API_KEY=" .env 2>/dev/null > .env.tmp
    echo "ANTHROPIC_API_KEY=$AKEY" >> .env.tmp
    mv .env.tmp .env && chmod 600 .env
  fi
fi
if grep -q "^ANTHROPIC_API_KEY=" .env 2>/dev/null; then
  if [ ! -x .venv/bin/python ]; then
    echo "Claude kutubxonasi o'rnatilmoqda (bir marta, 1 daqiqacha)..."
    python3 -m venv .venv && .venv/bin/python -m pip install -q --upgrade pip anthropic || {
      echo "O'rnatib bo'lmadi. Abobey kalit so'zlar usulida ishlaydi."; rm -rf .venv; }
  fi
  [ -x .venv/bin/python ] && PY=.venv/bin/python
fi

save_token() {  # .env dagi eski token va chat ID ni o'chirib, yangisini yozadi
  grep -v -e "^ABOBEY_TELEGRAM_TOKEN=" -e "^ABOBEY_TELEGRAM_CHAT_ID=" .env 2>/dev/null > .env.tmp
  echo "ABOBEY_TELEGRAM_TOKEN=$1" >> .env.tmp
  mv .env.tmp .env && chmod 600 .env
}

TOKEN="$(grep "^ABOBEY_TELEGRAM_TOKEN=" .env 2>/dev/null | head -1 | cut -d= -f2-)"
if [ -n "$TOKEN" ]; then
  ABOBEY_CHECK_TOKEN="$TOKEN" "$PY" main.py check-token
  CODE=$?
  if [ $CODE -eq 3 ]; then echo "Internet yoki SSL muammosi. Tuzatib, 'bash start.sh' ni qayta yozing."; exit 1; fi
  if [ $CODE -ne 0 ]; then echo "Saqlangan token ishlamayapti. Yangisini kiritamiz."; TOKEN=""; fi
fi

while [ -z "$TOKEN" ]; do
  echo
  echo "BotFather bergan tokenni joylashtiring (Cmd+V) va Enter bosing."
  echo "(Xavfsizlik uchun yozganingiz ekranda ko'rinmaydi.)"
  read -r -s INPUT || exit 1
  echo
  INPUT="$(printf '%s' "$INPUT" | tr -d '[:space:]')"
  if [ -z "$INPUT" ]; then echo "Hech narsa kiritilmadi. Qaytadan urinib ko'ring."; continue; fi
  ABOBEY_CHECK_TOKEN="$INPUT" "$PY" main.py check-token
  CODE=$?
  if [ $CODE -eq 0 ]; then
    TOKEN="$INPUT"
    save_token "$TOKEN"
  elif [ $CODE -eq 3 ]; then
    echo "Internet yoki SSL muammosi. Tuzatib, 'bash start.sh' ni qayta yozing."; exit 1
  else
    echo "Maslahat: BotFather'dagi tokenni to'liq nusxalang (raqamlar, ikki nuqta va harflar, hammasi bitta qator)."
  fi
done

if ! grep -q "^ABOBEY_TELEGRAM_CHAT_ID=" .env 2>/dev/null; then
  until "$PY" main.py telegram-setup; do
    [ $? -eq 3 ] && { echo "Internet yoki SSL muammosi."; exit 1; }
    echo
    echo "Telegram'da botingizga /start yozing, so'ng shu yerda Enter bosing (chiqish: Ctrl+C)."
    read -r _ || exit 1
  done
fi

echo
echo "Abobey ishga tushyapti (faqat virtual pul). To'xtatish: Ctrl+C. Terminal oynasini yopmang."

# MacBook uxlab qolmasligi uchun (faqat Abobey ishlayotgan paytda). Zaryadlovchini ulang, qopqoqni yopmang.
if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -is -w $$ &
  echo "MacBook uyqu rejimi o'chirildi (Abobey to'xtaganda qayta yoqiladi)."
fi

trap 'echo; echo "Abobey to'"'"'xtatildi."; exit 0' INT TERM
# Kutilmagan xatoda Abobey o'zi qayta ishga tushadi; Ctrl+C bilan to'liq to'xtaydi.
while true; do
  "$PY" main.py paper --telegram
  CODE=$?
  [ $CODE -eq 0 ] && break
  [ $CODE -eq 2 ] && { echo "Sozlama xatosi. Yuqoridagi xabarni o'qing."; exit 1; }
  if [ $CODE -eq 10 ]; then pull_updates; echo "Yangilangan Abobey ishga tushyapti..."; sleep 3; continue; fi
  echo "Abobey xato bilan to'xtadi (kod $CODE). 30 soniyadan keyin qayta ishga tushadi..."
  sleep 30
done
