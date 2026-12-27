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
    assert "1 EUR = <b>19,85</b> MDL" in text and "1 USD = <b>41,59</b> ₴" in text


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
        return httpx.Response(200, text=ECB)

    c = FxClient()
    c._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    fx = await c.latest()
    await c.close()
    assert fx.source == "ECB" and fx.day == date(2026, 12, 23)
    assert round(fx.cross("EUR", "RON"), 4) == 5.09 and round(fx.cross("EUR", "USD"), 4) == 1.175
    text = render_fx(fx)
    assert "ЕЦБ, 23.12.2026" in text and "MDL" not in text.split("<i>")[0]
