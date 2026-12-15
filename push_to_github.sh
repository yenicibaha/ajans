#!/usr/bin/env bash
# push_to_github.sh - AJANS GitHub Private Repo Otomatik Oluşturucu ve Pushlayıcı
# GitHub CLI (gh) kullanarak tek adımda private depo açar ve projeyi yükler.

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "🐙 GitHub Private Depo Hazırlanıyor: 'ajans'..."

# 1. GitHub CLI Giriş Kontrolü
if ! gh auth status >/dev/null 2>&1; then
    echo "🔑 GitHub CLI oturumu açık değil."
    echo "Tarayıcınız üzerinden oturum açmak için yönlendiriliyorsunuz (gh auth login)..."
    gh auth login -w -p https -s repo
fi

# 2. Varsa eski origin remote'u temizle
git remote remove origin 2>/dev/null || true

# 3. GitHub üzerinde 'ajans' adında private repo oluştur ve pushla
echo "🚀 'ajans' private deposu oluşturuluyor ve kodlar pushlanıyor..."
gh repo create ajans --private --source=. --remote=origin --push

echo "🎉 Tebrikler! 'ajans' reposu GitHub üzerinde private olarak oluşturuldu ve başarıyla pushlandı!"
gh repo view --web
