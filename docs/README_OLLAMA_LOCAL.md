# 🦙 AJANS — Ollama & LM Studio Yerel AI Rehberi (%100 Ücretsiz & İnternetsiz)

Hiçbir bulut sağlayıcısına ücret ödemeden ve kodunuzu bilgisayarınızdan dışarı çıkarmadan **%100 yerel (offline)** modellerle AJANS ekibini çalıştırabilirsiniz!

---

## Seçenek A: Ollama ile Kurulum (Önerilen)

### 1. Ollama'yı Kurun ve Kodlama Modelini İndirin
[ollama.com](https://ollama.com/) adresinden Ollama'yı indirdikten sonra araç çağırma (*tool calling*) destekli bir kodlama modeli çekin:

```bash
# 16GB+ RAM / Apple Silicon Mac için önerilen:
ollama pull qwen2.5-coder:14b

# 8GB RAM sistemler için hafif ve hızlı alternatif:
ollama pull qwen2.5-coder:7b
```

### 2. `.env` Ayarı (API Anahtarı Gerekmez!)
```bash
cp .env.example .env
```

```env
AI_PROVIDER=ollama
USE_OLLAMA=true
OLLAMA_BASE_URL=http://localhost:11434/v1
# İsterseniz indirdiğiniz modeli belirtin (varsayılan: qwen2.5-coder:14b):
AI_MODEL=qwen2.5-coder:14b
```

### 3. Başlatın
```bash
./setup_and_run.sh --ollama
```
2D Pixel Office kokpitinde (`http://localhost:3333`) tüm ajanların maliyeti **`$0.000 / ₺0,00`** olarak görünecektir!

---

## Seçenek B: LM Studio veya vLLM ile Kurulum

LM Studio'da **Local Server** özelliğini (varsayılan port `1234`) başlattıktan sonra `.env` dosyanızı şu şekilde ayarlayın:

```env
AI_PROVIDER=ollama
USE_OLLAMA=true
OLLAMA_BASE_URL=http://localhost:1234/v1
AI_MODEL=qwen2.5-coder-14b-instruct
```

Ardından `./setup_and_run.sh --ollama` komutuyla ekibi başlatabilirsiniz.
