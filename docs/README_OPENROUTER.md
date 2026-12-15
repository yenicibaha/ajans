# 🌐 AJANS — OpenRouter Rehberi (Tek Anahtarla 300+ Model & Hibrit Takım)

**OpenRouter**, tek bir API anahtarıyla Anthropic Claude, Google Gemini, OpenAI, DeepSeek, Meta Llama ve Qwen dahil **300'den fazla modeli** bir arada kullanmanızı sağlar.

AJANS ile OpenRouter kullanmanın en güçlü yanı **Hibrit Rüya Takımı (Hybrid Squad)** kurabilmenizdir!

---

## 1. API Anahtarı Alın
1. [OpenRouter Keys](https://openrouter.ai/keys) adresine gidin.
2. `sk-or-v1-...` ile başlayan anahtarınızı oluşturun.

## 2. `.env` Yapılandırması
```bash
cp .env.example .env
```

```env
AI_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-v1-BURAYA_ANAHTARINIZI_YAZIN
```

### Örnek Hibrit Takım Kurulumu (İsteğe Bağlı)
Varsayılan olarak AJANS, OpenRouter modunda her role en uygun modeli atar; ancak `.env` içinde kendi rüya takımınızı kurabilirsiniz:

```env
AI_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-v1-...

# Mimar: Claude Sonnet 4.6
AI_MODEL_LEAD=anthropic/claude-sonnet-4-6

# Backend: DeepSeek V3 (Çok düşük maliyetli ve güçlü kodlama)
AI_MODEL_BACKEND=deepseek/deepseek-chat

# Frontend: Gemini 2.5 Flash (Geniş bağlam ve hızlı UI)
AI_MODEL_FRONTEND=google/gemini-2.5-flash

# QA & Güvenlik: OpenAI GPT-4.1 Mini
AI_MODEL_QA=openai/gpt-4.1-mini
```

## 3. Başlatın
```bash
./setup_and_run.sh --openrouter
```

Çalışma esnasında `http://localhost:3333` adresindeki **2D Pixel Office** üzerinden herhangi bir ajana tıklayıp modelini canlı olarak değiştirebilirsiniz!
