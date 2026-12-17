#!/bin/bash
# Abobey papkasini GitHub'dagi repoga ulash (bir marta). Terminalda:  bash setup_github.sh
# Shundan keyin GitHub'da PR'ni merge qilsangiz, Abobey 10 daqiqa ichida o'zi yangilanadi.
# .env (token), config.json va baza fayllari tegilmaydi va GitHub'ga chiqmaydi.
cd "$(dirname "$0")" || exit 1
REPO="${1:-7ffdgp259v-ai/abobey}"

if ! command -v git >/dev/null 2>&1; then
  echo "git topilmadi. Ekranda chiqqan oynada 'Install' ni bosing, so'ng 'bash setup_github.sh' ni qayta yozing."
  xcode-select --install 2>/dev/null; exit 1
fi

# Shaxsiy (private) repo uchun GitHub'ga kirish: GitHub CLI (gh) brauzer orqali kiritadi, parol so'ramaydi.
if ! command -v gh >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "GitHub CLI o'rnatilmoqda (bir marta)..."; brew install gh || exit 1
  else
    echo "GitHub CLI kerak. https://cli.github.com saytidan macOS uchun yuklab o'rnating,"
    echo "so'ng 'bash setup_github.sh' ni qayta yozing."; exit 1
  fi
fi
if ! gh auth status >/dev/null 2>&1; then
  echo "Brauzer ochiladi: GitHub'ga kiring va ekrandagi kodni kiriting."
  gh auth login --hostname github.com --git-protocol https --web || exit 1
fi
gh auth setup-git >/dev/null 2>&1

if [ -d .git ]; then
  echo "Bu papka allaqachon GitHub'ga ulangan."; git remote -v | head -1
else
  git init -q -b main
  git remote add origin "https://github.com/$REPO.git"
  echo "GitHub'dan kod olinmoqda..."
  git fetch -q origin main || { echo "Repo topilmadi: $REPO"; rm -rf .git; exit 1; }
  # Mahalliy fayllarni GitHub versiyasiga tenglashtiradi (.env, config.json, *.db saqlanib qoladi)
  git reset -q --hard origin/main
  git branch -q --set-upstream-to=origin/main main
fi
echo "Tayyor! Endi Abobey GitHub'dagi o'zgarishlarni o'zi oladi. Ishga tushirish: bash start.sh"
