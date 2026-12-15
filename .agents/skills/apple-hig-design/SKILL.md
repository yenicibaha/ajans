---
name: apple-hig-design
description: Apple Human Interface Guidelines (HIG) kurallarına göre JSON veri uç noktalarından (layout, typography, color, tab-bars, lists-and-tables, sf-symbols, materials) tasarım standartlarını çeken ve SF Symbols, sistem renkleri ve sistem fontları ile arayüz tasarlayan beceri.
---

# Apple Human Interface Guidelines (HIG) Tasarım Becerisi

Bu beceri, web ve mobil arayüzleri resmi Apple Human Interface Guidelines standartlarına %100 uyumlu olarak tasarlamak için kullanılır.

## 1. Veri Kaynakları (Doğrudan JSON Erişimi)
Tasarım kuralları web sitelerinden değil, doğrudan developer.apple.com JSON veri uç noktalarından okunur:

* **Genel İndeks:**
  `https://developer.apple.com/tutorials/data/design/human-interface-guidelines.json`
* **Konu Detayları Formülü:**
  `https://developer.apple.com/tutorials/data/design/human-interface-guidelines/SAYFA.json`
* **Zorunlu Sayfalar:**
  - `layout.json`: Grid, safe area, margini padding, responsive boyutlandırma
  - `typography.json`: Dynamic Type, San Francisco ölçekleri, hiyerarşi
  - `color.json`: Semantik sistem renkleri (Light/Dark mode uyumlu)
  - `tab-bars.json`: Navigasyon ve tab bar yerleşim kuralları
  - `lists-and-tables.json`: Liste görünümleri, gruplama ve satır yükseklikleri
  - `sf-symbols.json`: Semantik ikon kullanımı ve ağırlık eşleştirmeleri
  - `materials.json`: Arka plan bulanıklıkları, translucency, vibrancy

## 2. Tasarım İlkeleri
1. **İkonografi:** Daima SF Symbols kullan.
2. **Renk Paleti:** Özel keyfi renkler yerine sistem renklerini (System Colors) kullan.
3. **Tipografi:** Yalnızca Apple sistem fontlarını (San Francisco, New York) ve Dynamic Type boyutlarını kullan.
4. **Kaynak Gösterme:** Her tasarım bileşeninin ve stil kararının yanına kaynak JSON sayfasını açıkça referans yaz.
