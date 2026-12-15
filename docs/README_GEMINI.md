# 🔵 AJANS — Google Gemini, Gemini CLI & Antigravity (`agy`) Rehberi

Bu rehber, **AJANS** otonom yazılım ekibini **Google AI Studio (Gemini API)**, **Google Gemini CLI** veya **Antigravity (`agy`)** ile nasıl çalıştıracağınızı açıklar.

---

## Yöntem 1: Google AI Studio API ile Çalıştırma (Ücretsiz veya Paid Tier)

### 1. Gemini API Anahtarı Alın
1. [Google AI Studio](https://aistudio.google.com/apikey) sayfasına gidin.
2. **Create API key** butonuna tıklayarak `AIzaSy...` ile başlayan anahtarınızı kopyalayın.

### 2. `.env` Dosyasını Yapılandırın
```bash
cp .env.example .env
```

**Tek Anahtar (Hızlı Kurulum):**
```env
AI_PROVIDER=gemini
GEMINI_API_KEY=<BURAYA_GEMINI_API_ANAHTARINIZI_YAZIN>
```

**🔥 4 Ayrı Ücretsiz Hesap ile 4x Kota Stratejisi (İsteğe Bağlı):**
Google AI Studio ücretsiz katmanında (Free Tier) dakika başı istek (RPM) limitine takılmamak için 4 farklı Google hesabından aldığınız anahtarları her ajana ayrı ayrı atayabilirsiniz:
```env
AI_PROVIDER=gemini
GEMINI_API_KEY_LEAD=<HESAP_1_ANAHTARI>
GEMINI_API_KEY_BACKEND=<HESAP_2_ANAHTARI>
GEMINI_API_KEY_FRONTEND=<HESAP_3_ANAHTARI>
GEMINI_API_KEY_QA=<HESAP_4_ANAHTARI>
```

### 3. Başlatın
```bash
./setup_and_run.sh --gemini
```
* **Varsayılan Rol Dağılımı:** Mimari ve QA için `gemini-2.5-pro`, hızlı Backend/Frontend kodlaması için `gemini-2.5-flash` kullanılır (Dashboard üzerinden dilediğiniz an değiştirebilirsiniz).

---

## Yöntem 2: Google Gemini CLI veya Antigravity (`agy`) ile Çalıştırma

API anahtarı yerine doğrudan Google hesabınızla giriş yaptığınız CLI araçlarını kullanmak için:

### Gemini CLI ile:
```bash
npm install -g @google/gemini-cli
gemini   # İlk kez çalıştırıp Google hesabınızla giriş yapın
./start_cli_squad.sh --gemini
```

### Antigravity (`agy`) CLI ile:
```bash
./start_cli_squad.sh --agy
# veya kısayol betiğiyle:
./start_agy_squad.sh
```

> Kök dizindeki [`GEMINI.md`](../GEMINI.md) dosyası Gemini CLI tarafından otomatik olarak okunur ve kalite/güvenlik kurallarını devreye alır.
