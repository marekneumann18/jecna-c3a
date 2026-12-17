# ⚡ Ječná Suplování & Rozvrh C3a

Moderní webová aplikace a Discord notifikátor pro třídu **C3a** na SPŠE Ječná.  
Funguje jak lokálně, tak **zcela zdarma v cloudu na GitHub Pages & GitHub Actions** bez nutnosti mít zapnutý vlastní počítač!

---

## 📱 Jak nahrát stránku na GitHub a dívat se na ni kdekoli (mobil / PC)

Tato stránka je navržena tak, že **funguje přímo na GitHub Pages** jako samostatná webová aplikace. Nemusíš mít spuštěný žádný server – web si stahuje data ze školy přímo z prohlížeče!

### 1. Vytvoření repozitáře na GitHubu
1. Jdi na [github.com/new](https://github.com/new) a přihlas se.
2. Pojmenuj repozitář třeba `jecna-c3a` (nech ho Public) a klikni na **Create repository**.

### 2. Nahrání kódu (stačí zadat do terminálu)
V terminálu spusť (nahraď `TVUJ_GITHUB_USERNAME`):
```bash
cd /home/mark/.gemini/antigravity/scratch/jecna-supl-c3a
git remote add origin https://github.com/TVUJ_GITHUB_USERNAME/jecna-c3a.git
git push -u origin main
```

### 3. Zapnutí GitHub Pages (aby byla stránka online)
1. Ve svém repozitáři na GitHubu klikni nahoře na **Settings** (Ozubené kolečko).
2. V levém menu klikni na **Pages**.
3. V sekci **Build and deployment** vyber:
   - Source: **Deploy from a branch**
   - Branch: **`main`** / Folder: **`/ (root)`**
4. Klikni na **Save**.
5. Během 1–2 minut bude tvá stránka live na adrese:  
   👉 **`https://TVUJ_GITHUB_USERNAME.github.io/jecna-c3a/`**

Můžeš si ji otevřít na mobilu a dokonce přidat na plochu jako aplikaci (PWA)!

---

## 🔔 Automatické Discord notifikace přes GitHub Actions (zcela zdarma)

Chceš, aby ti chodily zprávy o suplování na Discord, i když máš vypnutý počítač?  
V repozitáři je připravený automatický workflow `.github/workflows/discord-notifier.yml`.

1. V repozitáři na GitHubu jdi do **Settings** ➡️ **Secrets and variables** ➡️ **Actions**.
2. Klikni na zelené tlačítko **New repository secret**.
3. Do pole **Name** zadej: `DISCORD_WEBHOOK_URL`
4. Do pole **Secret** vlož svou URL adresu Discord webhooku.
5. Klikni na **Add secret**.

⚠️ Webhook URL patří **jen** do tohoto secreta. Repozitář je veřejný, takže URL v `config.json` (nebo kdekoliv jinde v gitu) znamená, že komukoli může posílat zprávy do tvého kanálu. V `config.json` proto zůstává `discord_webhook_url` prázdné.

Hotovo! GitHub Actions bude od pondělí do pátku (každých 30 minut mezi 06:00 a 20:00) automaticky kontrolovat suplování pro C3a. Zprávy ale dostaneš **nejvýše dvě na jeden den**:

1. první, když se objeví **předběžný rozvrh (v přípravě)** — žlutý embed s ⚠️,
2. druhá, když je rozvrh **finální** — modrý embed.

Opakované kontroly, které najdou stejný stav, už nic neposílají. Které fáze už byly odeslány, si workflow pamatuje v souboru `state/supl_state.json`, který si sám ukládá zpět do repa.

Navíc: pokud škola **finální rozvrh po zveřejnění ještě změní**, dorazí jedna aktualizační zpráva s 🔄 v názvu (a další už ne, dokud se obsah zase nezmění). Tuhle aktualizaci lze v `config.json` vypnout přes `"notify_on_final_update": false`; přípravu zase přes `"notify_on_in_work": false`.

---

## 💻 Lokální spuštění na počítači (volitelné)

Pokud chceš aplikaci provozovat lokálně:
```bash
export DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/…"   # ať se necommituje do repa
python3 server.py 8080
```
Otevři: **[http://localhost:8080](http://localhost:8080)**

Webhook URL můžeš zadat i v nastavení v aplikaci, ale pak ji nikdy necommituj — patří do `DISCORD_WEBHOOK_URL` (nebo do GitHub secreta), protože repozitář je veřejný.

Pro kontrolu bez odesílání zpráv: `python3 supl_service.py --dry-run`, testy: `python3 -m unittest test_supl_service -v`.

---

## 📚 Vysvětlivky předmětů C3a

- **PV:** Programové vybavení
- **WA:** Webové aplikace
- **DS:** Databázové systémy
- **PSS:** Počítačové sítě a systémy
- **CIT:** Cvičení z informatiky
- **MVH:** Multimedia a vývoj her
- **EK:** Ekonomika
- **TI:** Teoretická informatika
- **C:** Český jazyk
- **M:** Matematika
- **A:** Anglický jazyk
- **TV:** Tělesná výchova
