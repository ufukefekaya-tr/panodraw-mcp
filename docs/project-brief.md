# Panodraw MCP project brief

[English README](../README.md) · [Türkçe README](../README.tr.md)

[Türkçe tanıtım görselleri](media/showcase/README.md) · [Dikey sunum](media/showcase/Panodraw-MCP-Telefon.pdf) · [36 sayfalık örnek proje](media/vacuum.pdf)

Dikey 1080 × 1920 videoda konuşmacıya bir yarı, devreye bir yarı ayırın. 1080 × 960 görselleri kırpmadan kullanın. 36 numaralı teli gösterip X1:1 klemens planına geçin. Görsellerdeki renkler tanıtıma özeldir. Özgün PDF ekranında geçişi kaydetmek için 3. paftadan 15. sayfaya ve geri gidin.

## English

**Panodraw MCP is a local ECAD engineering preview for machine and automation panels.** It creates reviewable electrical drawings and wiring schedules from a versioned, source-bound model. An MCP client can author and revise that model. The CLI can run the same operations using JSON.

Panel builders, automation engineers and technical reviewers can start with one shared record of devices, connections, terminals and I/O. Panodraw gives each physical conductor a stable identity, regenerates the drawing package after a change and reads the exported files back against the exact model revision.

**What to show**

1. Start with the [technical symbols](media/symbol-catalog.pdf). The [native DXF](media/symbol-catalog.dxf) contains the same original vector geometry.
2. Open the synthetic [12 V sensor input PDF](media/field-input.pdf) and [DXF](media/field-input.dxf). Follow numbered conductors through X1 to the PLC input. Show identical terminal and wire references in both formats.
3. Run the [automation demo](../examples/automation_demo.py) using the README commands. It creates a local project with VFD and servo branches plus Ethernet, EtherCAT, serial and motor-feedback connections.
4. Show how the build manifest ties the model, renderer and artifact files together. Explain how an independent RED finding produces a reviewed revision through the [review loop](review.md).

**Suggested introduction**

> Panodraw MCP brings source-bound ECAD workflows to MCP clients and the terminal. Build an industrial panel model, trace the wiring, generate technical PDF and DXF drafts, then check the exported files against the design revision.

## Türkçe

**Panodraw MCP, makine ve otomasyon panoları için yerel ECAD mühendislik önizlemesidir.** Kaynaklara bağlı, revizyonlu elektrik modelinden incelenebilir paftalar ve bağlantı listeleri üretir. Modeli MCP istemcisiyle oluşturup değiştirebilir veya aynı işlemleri komut satırında JSON ile çalıştırabilirsiniz.

Pano tasarımcıları, otomasyon mühendisleri ve denetçiler cihazları, bağlantıları, klemensleri ve I/O’yu ortak bir mühendislik kaydında takip eder. Fiziksel teller kalıcı kimlik taşır. Model değiştiğinde pafta ve listeler yeniden üretilir. Çıktılar üretildikleri revizyon üzerinden geri okunur.

**Gösterim akışı**

1. [Teknik sembol seçkisini](media/symbol-catalog.pdf) açın. [DXF dosyası](media/symbol-catalog.dxf) aynı vektör geometrisini içerir.
2. Sentetik [12 V sensör girişinin PDF](media/field-input.pdf) ve [DXF](media/field-input.dxf) paftalarını açın. Numaralı telleri X1 klemenslerinden PLC girişine kadar izleyin.
3. README’deki komutlarla [otomasyon demosunu](../examples/automation_demo.py) çalıştırın. Yerel projede frekans sürücüsü ve servo kolları ile Ethernet, EtherCAT, seri bağlantı ve motor geri beslemesi oluşur.
4. Manifestin model, çizim motoru ve dosyaları aynı revizyona nasıl bağladığını gösterin. [İnceleme döngüsünde](review.md) RED bulgusunun hangi yolla düzeltilip tekrar sınandığını anlatın.

**Kısa anlatım**

> Panodraw MCP, kaynaklara bağlı ECAD iş akışını MCP istemcisine ve komut satırına taşır. Pano modelini kurun, bağlantıları izleyin, teknik PDF ve DXF taslaklarını üretin ve gerçek dosyaları tasarım revizyonuna göre doğrulayın.

## Evidence for product communications

| Claim | Evidence in this snapshot |
| --- | --- |
| Local MCP and CLI share a service | Two-platform local installation opened 13 stdio tools, generated and verified a package, then reopened the same model in a new session. |
| Real technical output | Included synthetic PDF and DXF examples. Export readback checks CAD geometry, physical connections, PDF targets and artifact hashes against the archived model. |
| Versioned technical symbols | A data-only catalog binds shape, pins and source information to a revision. The final independent masked review recognized 22 of 25 symbol families at 400 dpi. |
| Regression coverage | Version 0.1.0a13 passed 391 tests on Windows. The earlier symbol snapshot passed 145 tests on Windows and WSL Linux. |
| [Example project](media/vacuum.pdf) | Follow terminal X1:1 from sheet 3 to the terminal plan on page 15 and back. The sample has 14 circuit sheets and 50 terminals. |

The term **engineering preview** describes this branch. Every drawing package carries review-draft status. Formal IEC conformity, hardware qualification, protection selection, construction approval and the final visual comparison across panel families remain release gates. Present the samples as synthetic engineering examples.

## Next documentation milestones

1. Extend print-scale review across paper sizes and dense circuits.
2. Check wire returns, contact images and reciprocal references across panel variants.
3. Independent artifact assessment across multiple panel families, followed by distribution and release review.
