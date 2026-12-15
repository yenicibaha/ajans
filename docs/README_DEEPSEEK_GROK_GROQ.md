# 🐳 AJANS — DeepSeek, xAI Grok & Groq Kurulum Rehberi

Bu rehber, yüksek hız veya ultra düşük token maliyeti sunan **DeepSeek (V3 & R1)**, **xAI Grok** ve **Groq LPU** sağlayıcılarıyla AJANS'ı nasıl çalıştıracağınızı gösterir.

---

## 1. DeepSeek (DeepSeek-V3 & DeepSeek-R1)

DeepSeek, kodlama kalitesi/fiyat oranında piyasadaki en ekonomik seçeneklerden biridir. AJANS varsayılan olarak Mimar ve QA rollerine `deepseek-reasoner` (R1), Backend ve Frontend rollerine hızlı `deepseek-chat` (V3) atar.

1. [DeepSeek Platform](https://platform.deepseek.com/) üzerinden API anahtarı alın.
2. `.env` dosyanıza ekleyin:
   ```env
   AI_PROVIDER=deepseek
   DEEPSEEK_API_KEY=sk-BURAYA_DEEPSEEK_ANAHTARINIZI_YAZIN
   ```
3. Başlatın:
   ```bash
   ./setup_and_run.sh --deepseek
   ```

---

## 2. xAI Grok (`grok-3` & `grok-3-mini`)

1. [xAI Console](https://console.x.ai/) üzerinden `xai-...` API anahtarınızı oluşturun.
2. `.env` dosyanıza ekleyin:
   ```env
   AI_PROVIDER=grok
   XAI_API_KEY=xai-BURAYA_ANAHTARINIZI_YAZIN
   ```
3. Başlatın:
   ```bash
   ./setup_and_run.sh --grok
   ```

---

## 3. Groq LPU (Ultra Hızlı Açık Kaynak Modeller)

Groq donanımı saniyede yüzlerce token üreterek Llama 3.3 70B gibi modellerde anlık tepki süresi sunar.

1. [Groq Console](https://console.groq.com/keys) üzerinden `gsk_...` anahtarınızı alın.
2. `.env` dosyanıza ekleyin:
   ```env
   AI_PROVIDER=groq
   GROQ_API_KEY=gsk_BURAYA_ANAHTARINIZI_YAZIN
   ```
3. Başlatın:
   ```bash
   ./setup_and_run.sh --groq
   ```
