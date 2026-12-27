from datetime import date

from bot.modules.portfolio import render_fx
from bot.modules.portfolio.fx import parse_fx

XML = """<?xml version="1.0" encoding="utf-8"?>
<DataSet xmlns="http://www.bnr.ro/xsd">
 <Header><Publisher>National Bank of Romania</Publisher><PublishingDate>2026-12-23</PublishingDate></Header>
 <Body>
  <Subject>Reference rates</Subject>
  <OrigCurrency>RON</OrigCurrency>
  <Cube date="2026-12-22">
   <Rate currency="EUR">5.0900</Rate><Rate currency="USD">4.3400</Rate>
   <Rate currency="MDL">0.2560</Rate><Rate currency="UAH">0.1040</Rate>
  </Cube>
  <Cube date="2026-12-23">
   <Rate currency="EUR">5.0910</Rate><Rate currency="USD">4.3300</Rate>
   <Rate currency="HUF" multiplier="100">1.2300</Rate>
   <Rate currency="MDL">0.2565</Rate><Rate currency="UAH">0.1041</Rate>
  </Cube>
 </Body>
</DataSet>"""


def test_parse_and_render():
    fx = parse_fx(XML)
    assert fx.day == date(2026, 12, 23) and fx.rates["HUF"] == 0.0123
    assert round(fx.cross("EUR", "USD"), 4) == round(5.091 / 4.33, 4)
    assert round(fx.change("USD", "RON"), 3) == round((4.33 / 4.34 - 1) * 100, 3)
    text = render_fx(fx)
    assert "НБР Румынии, 23.12.2026" in text
    assert "🇪🇺 1 EUR = <b>5,0910</b> lei" in text and "🇺🇸 1 USD = <b>4,3300</b> lei  🔴" in text
    assert "1 USD = <b>0,8505</b> €" in text and "1 EUR = <b>1,1758</b> $" in text
    assert "MDL" not in text and "курс гривны сейчас недоступен" in text


def test_uah_from_nbu():
    from bot.modules.portfolio.fx import parse_nbu, with_uah
    fx = parse_fx(XML)
    nbu = [{"cc": "USD", "rate": 41.6, "exchangedate": "24.12.2026"},
           {"cc": "EUR", "rate": 48.9, "exchangedate": "24.12.2026"},
           {"cc": "RON", "rate": 9.61, "exchangedate": "24.12.2026"}]
    day, now = parse_nbu(nbu)
    fx = with_uah(fx, day, now, {"USD": 41.5, "EUR": 48.9, "RON": 9.6})
    assert fx.cross("USD", "UAH") == 41.6 and fx.cross("RON", "UAH") == 9.61
    assert round(fx.change("USD", "UAH"), 3) == round((41.6 / 41.5 - 1) * 100, 3)
    text = render_fx(fx)
    assert "🇷🇴 1 RON = <b>9,610</b> ₴" in text and "🇪🇺 1 EUR = <b>48,90</b> ₴  ⚪" in text
    assert "Национального банка Украины на 24.12.2026" in text


ECB = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
 <gesmes:subject>Reference rates</gesmes:subject>
 <Cube>
  <Cube time="2026-12-23"><Cube currency="USD" rate="1.1750"/><Cube currency="RON" rate="5.0900"/></Cube>
  <Cube time="2026-12-22"><Cube currency="USD" rate="1.1700"/><Cube currency="RON" rate="5.0880"/></Cube>
 </Cube>
</gesmes:Envelope>"""


async def test_fallback_to_ecb():
    import httpx
    from bot.modules.portfolio.fx import FxClient

    def handler(request):
        if request.url.host == "www.bnr.ro":
            return httpx.Response(200, text="<html><title>Error</title></html>")
        if request.url.host == "bank.gov.ua":
            return httpx.Response(503)
        return httpx.Response(200, text=ECB)

    c = FxClient()
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fx = await c.latest()
    await c.close()
    assert fx.source == "ECB" and fx.day == date(2026, 12, 23)
    assert round(fx.cross("EUR", "RON"), 4) == 5.09 and round(fx.cross("EUR", "USD"), 4) == 1.175
    text = render_fx(fx)
    assert "ЕЦБ, 23.12.2026" in text and "₴" not in text
