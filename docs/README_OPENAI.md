# 🟢 AJANS — OpenAI (GPT-4.1 / GPT-4o / o4-mini) & Codex CLI Rehberi

Bu rehber, **AJANS** otonom yazılım ekibini **OpenAI API** veya **OpenAI Codex CLI** (ChatGPT Plus / Pro / Team aboneliği) ile nasıl çalıştıracağınızı anlatır.

---

## Yöntem 1: OpenAI API Anahtarı ile Çalıştırma

AJANS'ın `engine/openai_client.py` istemcisi hem amiral gemisi kodlama modellerini (`gpt-4.1`, `gpt-4o`, `gpt-4.1-mini`) hem de muhakeme (`reasoning_effort`) destekli `o3-mini` / `o4-mini` modellerini destekler.

### 1. API Anahtarı Alın
1. [OpenAI Platform API Keys](https://platform.openai.com/api-keys) sayfasına gidin.
2. **Create new secret key** ile `sk-...` anahtarınızı oluşturun.

### 2. `.env` Dosyasını Ayarlayın
```bash
cp .env.example .env
```

```env
AI_PROVIDER=openai
OPENAI_API_KEY=<BURAYA_OPENAI_API_ANAHTARINIZI_YAZIN>
```

**Varsayılan Akıllı Model Dağılımı (Maliyet/Performans Optimize):**
* **Leo (Tech Lead):** `gpt-4.1` (Derin mimari ve OpenAPI kontrat tasarımı)
* **Brock (Backend):** `gpt-4.1` (API ve veritabanı kodlama)
* **Faye (Frontend):** `gpt-4.1-mini` (Hızlı ve ekonomik UI bileşenleri)
* **Quinn (QA & Güvenlik):** `o4-mini` (Yüksek muhakeme ile test ve güvenlik denetimi)

İsterseniz `.env` içinde tek bir modeli tüm ekibe zorlayabilirsiniz:
```env
AI_MODEL=gpt-4.1-mini
```

### 3. Başlatın
```bash
./setup_and_run.sh --openai
```

---

## Yöntem 2: OpenAI Codex CLI ile Çalıştırma (ChatGPT Aboneliği)

ChatGPT aboneliğinizle çalışan resmi `@openai/codex` CLI aracını kullanıyorsanız:

```bash
npm install -g @openai/codex
codex login
./start_cli_squad.sh --codex
```

---

## Özel OpenAI Uyumlu Sunucu (Azure / LiteLLM / vLLM) Kullanımı

Kurumsal bir OpenAI proxy'si veya LiteLLM ağ geçidi kullanıyorsanız `.env` içinde `OPENAI_BASE_URL` tanımlamanız yeterlidir:
```env
AI_PROVIDER=openai
OPENAI_API_KEY=your_gateway_token
OPENAI_BASE_URL=https://your-litellm-gateway.example.com/v1
AI_MODEL=gpt-4.1
```
