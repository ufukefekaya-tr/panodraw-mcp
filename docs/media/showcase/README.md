# Panodraw MCP görselleri

[Örnek projeyi indir](../vacuum.pdf) · [Telefon sunumu](Panodraw-MCP-Telefon.pdf) · [Yatay kapak](cover-tr.png) · [Türkçe README](../../../README.tr.md)

Görseller, iki panolu vakum şekillendirme makinesinin örnek projesinden hazırlandı. Her birini **1080 × 960** piksel olarak açabilirsiniz. İki görsel üst üste **1080 × 1920** piksellik dikey ekranı doldurur. [Telefon sunumunda](Panodraw-MCP-Telefon.pdf) her çift tek sayfadadır.

| Üst yarı | Alt yarı |
| --- | --- |
| [![Panodraw MCP ve motor bağlantısı](Yarim-01-kapak.png)](Yarim-01-kapak.png) | [![İki panolu örneğin kapsamı](Yarim-02-ornek-proje.png)](Yarim-02-ornek-proje.png) |
| [![FR1 çıkışındaki 36 numaralı tel](Yarim-03-tel-36.png)](Yarim-03-tel-36.png) | [![X1:1 klemensinin iç ve dış hedefleri](Yarim-04-klemens-X1.png)](Yarim-04-klemens-X1.png) |
| [![KM1 ana kontakları ve bobin referansı](Yarim-05-ana-kontaklar.png)](Yarim-05-ana-kontaklar.png) | [![KM1 bobini ve kontak referansları](Yarim-06-bobin-KM1.png)](Yarim-06-bobin-KM1.png) |
| [![K1 rölesinin kumandası](Yarim-07-role-K1.png)](Yarim-07-role-K1.png) | [![W09 kablosu ve YV1 valf bağlantısı](Yarim-08-valf-YV1.png)](Yarim-08-valf-YV1.png) |

## Şemadan klemens planına

[Özgün PDF’yi](../vacuum.pdf) iç bağlantı destekleyen bir okuyucuda açın. 3. paftada **X1:1** klemensini seçin. 15. sayfadaki ilk satırda pano içindeki **36** numaralı teli ve motora giden **37** numaralı teli birlikte görebilirsiniz. **/3** bağlantısı devreye döner.

[![P1 klemens planının özgün PDF görünümü](terminal-plan.png)](../vacuum.pdf)

| DXF | İzlenecek bağlantı |
| --- | --- |
| [03 · Güç](sheet-0003.dxf) | FR1:T1 → X1:1 → W03 damar 1 → M1:U |
| [09 · Kumanda](sheet-0009.dxf) | KM1 bobini ve /3.C1 üzerinden ana kontaklara dönüş |
| [10 · Valf](sheet-0010.dxf) | K1 kontağı, X5 klemensleri ve YV1 bobini |
| [P1 · Klemens planı](terminal-plan-0001.dxf) | X1’in pano ve saha tarafları |

Paftaları [örnek makine betiğiyle](../../../examples/vacuum/run.py) yeniden üretebilirsiniz. DXF dosyalarını açarken [DINish](../../../src/panodraw_mcp/fonts/) yazı tipini kullanın. Tanıtım görsellerindeki renkler, okuyucunun devreyi takip etmesine yardımcı olur. Gerçek iletken renkleri için proje verilerine bakın. Örnek çalışma inceleme taslağıdır.
