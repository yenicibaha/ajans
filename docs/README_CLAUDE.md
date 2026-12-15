# 🟣 AJANS — Anthropic Claude & Claude Code Kurulum Rehberi

Bu rehber, **AJANS** otonom 4'lü yazılım ekibini **Anthropic Claude API** (`claude-sonnet-4-6`, `claude-opus-4-6`, `claude-3-5-haiku`) veya **Claude Code CLI** aboneliğinizle nasıl çalıştıracağınızı adım adım anlatır.

---

## Yöntem 1: Anthropic API Anahtarı ile Otonom Çalıştırma (Önerilen)

AJANS'ın yerleşik `engine/claude_client.py` istemcisi **Anthropic Ephemeral Prompt Caching** özelliğini otomatik kullanır. Bu sayede sistem kuralları ve araç tanımları önbelleğe alınır; ardışık turlarda **%90'a varan prompt token tasarrufu** sağlanır.

### 1. API Anahtarı Alın
1. [Anthropic Console](https://console.anthropic.com/) adresine gidin ve giriş yapın.
2. **API Keys** menüsünden **Create Key** butonuna tıklayarak `sk-ant-...` ile başlayan anahtarınızı kopyalayın.

### 2. `.env` Dosyasına Ekleyin
Proje kök dizininde `.env` dosyasını oluşturup anahtarınızı yapıştırın:

```bash
cp .env.example .env
```

`.env` içindeki ilgili satırı doldurun:
```env
AI_PROVIDER=claude
ANTHROPIC_API_KEY=<BURAYA_KENDI_CLAUDE_API_ANAHTARINIZI_YAZIN>
```

> **İsteğe Bağlı (Çoklu Hesap / Ayrı Model Stratejisi):**
> İsterseniz her rol için ayrı API anahtarı veya farklı Claude modeli tanımlayabilirsiniz:
> ```env
> AI_MODEL_LEAD=claude-opus-4-6
> AI_MODEL_BACKEND=claude-sonnet-4-6
> AI_MODEL_FRONTEND=claude-sonnet-4-6
> AI_MODEL_QA=claude-3-5-haiku-20241022
> ```

### 3. Ekibi ve 2D Pixel Office Kokpitini Başlatın
```bash
./setup_and_run.sh --claude
```
Tarayıcınızda otomatik olarak **`http://localhost:3333`** açılacaktır!

---

## Yöntem 2: Claude Code CLI (Pro / Max Aboneliği) ile Çalıştırma

API bakiyesi yüklemek yerine mevcut **Claude Pro / Claude Max** aboneliğinizi kullanan resmi `claude` CLI aracınızla tüm ekibi tmux panellerinde koşturabilirsiniz:

### 1. Claude Code Kurulumu
```bash
npm install -g @anthropic-ai/claude-code
claude login
```

### 2. 4 Kişilik Claude Code Ekibini Başlatın
```bash
./start_cli_squad.sh --claude
```
Bu komut 4 ayrı tmux panelinde **Leo (Lead)**, **Quinn (QA)**, **Brock (Backend)** ve **Faye (Frontend)** rollerini `CLAUDE.md` ve `prompts/*.md` kurallarıyla başlatır.

---

## Yöntem 3: Doğrudan Tekil Claude Code Oturumunda Kullanım

Bu depoda kök dizinde özel yapılandırılmış [`CLAUDE.md`](../CLAUDE.md) ve [`AGENTS.md`](../AGENTS.md) dosyaları bulunur. Proje klasöründe doğrudan `claude` komutunu çalıştırdığınızda Claude otomatik olarak AJANS mimarisini ve 300+ ECC yeteneğini tanır.
