# 💻 AJANS — Cursor, Windsurf & OpenCode Entegrasyon Rehberi

AJANS yalnızca terminal tabanlı otonom worker motoruyla değil; aynı zamanda **Cursor**, **Windsurf** ve **OpenCode** gibi yapay zeka destekli IDE'lerle de tam uyumlu olacak şekilde tasarlanmıştır.

---

## 1. Cursor & Windsurf IDE İçinde Kullanım

Bu depoyu Cursor veya Windsurf ile açtığınızda:
* Kök dizindeki [`.cursorrules`](../.cursorrules) ve [`AGENTS.md`](../AGENTS.md) dosyaları otomatik olarak algılanır.
* IDE içindeki Agent/Composer panelinde aşağıdaki rolleri doğrudan çağırabilirsiniz:
  * `@prompts/lead.md specs/PRD.md dosyasını analiz et ve mimari kontratları oluştur.`
  * `@prompts/backend.md collaboration/board.md üzerindeki BE-01 görevini uygula.`
  * `@prompts/frontend.md collaboration/board.md üzerindeki FE-01 görevini uygula.`
  * `@prompts/qa.md python3 tests/qa_gate.py çalıştırarak güvenlik denetimi yap.`

Aynı anda görsel takip için arka planda 2D Pixel Office'i açabilirsiniz:
```bash
./run_dashboard.sh
```

---

## 2. OpenCode CLI ile 4'lü Tmux Ekibi Başlatma

Sisteminizde [OpenCode](https://opencode.ai) kuruluysa tüm ekibi aynı anda tmux panellerinde başlatmak için:

```bash
./start_cli_squad.sh --opencode
```

---

## 3. Hibrit İş Akışı (IDE + Otonom Arka Plan Ekibi)

Pek çok geliştirici şu hibrit akışı tercih eder:
1. Siz **Cursor / Windsurf** içinde `frontend/` üzerinde çalışırken,
2. Arka planda `python3 engine/worker.py --role backend --provider claude` ve `python3 engine/worker.py --role qa --provider claude` çalıştırarak API ve testlerin otonom tamamlanmasını sağlayabilirsiniz!
