# Mafiya bot

## Ishga tushirish
1. @BotFather'da bot oching va tokenni oling.
2. HTTPS manzil oling. Sinov uchun: `cloudflared tunnel --url http://localhost:8080`
3. Buyruqlar (Python 3.12+):

       pip install -r requirements.txt
       cp .env.example .env      # keyin .env ichiga token va HTTPS manzilni yozing
       python server.py

4. Botga /start yuboring, tilni tanlang, «O‘YIN»ni bosing va do‘stlarni taklif qiling (6–12 kishi).

## 24/7 hosting
Doimiy ishlaydigan server kerak (masalan, Oracle Cloud Always Free VM; shartlarini saytidan tekshiring).
`server.py`ni systemd xizmati sifatida `Restart=always` bilan qo‘ying, HTTPS uchun Caddy yoki Cloudflare Tunnel ishlating.
Uxlab qoladigan bepul tariflar bu o‘yinga mos emas. `mafia.db` faylini saqlab qoling.

## Hozircha yo‘q
Ovozli chat (WebRTC), LLM/ovozli boshlovchi, kanal obunasini tekshirish. Boshlovchi hozir tayyor matnlar bilan ishlaydi.

## Ikki rejim
`WEBAPP_URL` bo‘sh bo‘lsa o‘yin faqat chatda ishlaydi (domen kerak emas). To‘ldirilsa, chat va Web App birga ishlaydi.
