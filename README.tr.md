# Panodraw MCP

**Endüstriyel kontrol panoları için yerel ECAD otomasyonu.**

Panodraw, revizyonlu elektrik modelinden incelenebilir PDF, DXF ve bağlantı listeleri üretir. Projeyi MCP istemcisinden veya komut satırından oluşturabilir, fiziksel bağlantıları izleyebilir ve dışa aktarılan dosyaları üretildikleri revizyona göre doğrulayabilirsiniz.

[**English**](README.md) · [Hızlı başlangıç](#hızlı-başlangıç) · [MCP bağlantısı](#mcp-bağlantısı) · [Önizleme durumu](#önizleme-durumu) · [Tanıtım için proje özeti](docs/project-brief.md)

[![Panodraw mühendislik önizlemesinden 12 teknik sembol.](docs/media/symbol-catalog.png)](docs/media/symbol-catalog.pdf)

> **Mühendislik önizlemesi** · Python 3.12 · Windows ve Linux · MCP stdio ve CLI · Apache-2.0

## Ne yapabilirsiniz?

| İş akışı | Panodraw’ın sağladığı |
| --- | --- |
| Pano modelini kurun | Cihazları, fiziksel uçları, netleri, telleri, kabloları, damarları, klemensleri ve I/O’yu revizyonlu modelde işleyin. Dayanakları ve açık teknik soruları kaydedin. |
| Projeyi revize edin | Beklenen model özetiyle bir işlem grubu uygulayın. Etiketler değişirken fiziksel kimlikler ve mevcut geçerli tel numaraları korunsun. Projeyi yeni oturumdan açın. |
| Çizin ve belgeleyin | TECHNICAL PDF ve DXF üretin. Malzeme, tel, kablo ve damar, klemens, I/O ve desteklenen ağ bağlantıları için CSV ve JSON alın. |
| Sembol ekleyin | v2 projeye sürümlü veri kataloğu bağlayın. Sembolleri gerçek cihaz uçlarıyla eşleştirin. PDF ve DXF aynı geometriden üretilir. |
| Gerçek çıktıyı kontrol edin | Yazılan dosyaları geri okuyun. Pafta, model ve manifest eşleşmesini doğrulayın. Elektrik ve görsel inceleme kayıtlarını doğru revizyona bağlayın. |

İlk uzmanlık alanı makine ve otomasyon panoları. Motor beslemesi, saha girişleri, frekans sürücüsü, servo, Ethernet, EtherCAT, RS-485 ve motor geri besleme örnekleri repoda bulunur.

## Hızlı başlangıç

Bu özel repoya okuma yetkisi, Python 3.12 ve [uv](https://docs.astral.sh/uv/getting-started/installation/) gerekir.

~~~sh
git clone --branch codex/ecad-preview https://github.com/ufukefekaya-tr/panodraw-mcp.git
cd panodraw-mcp
uv sync --locked --python 3.12
uv run --locked panodraw --help
uv run --locked python examples/automation_demo.py ./workspace
~~~

Otomasyon örneği iki mahfazalı sentetik bir proje oluşturur. Önizleme koşusu dokuz pafta, 36 iletken ve dört konnektör düzeyinde bağlantı üretti. Dosyalar `workspace/projects/automation-review/builds/review` altında üretilir. Baştan tekrar üretmek için yeni bir çalışma alanı kullanın. Daha küçük bir örnek için [motor besleme demosunu](examples/demo.py) aynı komutla çalıştırabilirsiniz.

~~~text
workspace/projects/automation-review/builds/review/
├── TECHNICAL/         PDF ve pafta başına DXF
├── lists/             CSV ve JSON mühendislik listeleri
├── fonts/             Çizim paketinin yazı tipleri ve bildirimleri
├── model.json         Çıktıyı üreten model
└── manifest.json      Revizyon, motor ve dosya özetleri
~~~

<details>
<summary>Sentetik saha girişinin gerçek paftasını açın</summary>

[![Panodraw ile üretilmiş sentetik 12 V saha giriş paftası.](docs/media/field-input.png)](docs/media/field-input.pdf)

Tel ve klemens kimliklerini [PDF](docs/media/field-input.pdf) ve [DXF](docs/media/field-input.dxf) üzerinde inceleyebilirsiniz.

</details>

## MCP bağlantısı

MCP istemcisine yerel stdio sunucusunu ekleyin. Repo ve proje verisi dizinleri için kendi bilgisayarınızdaki mutlak yolları kullanın.

~~~json
{
  "mcpServers": {
    "panodraw": {
      "command": "uv",
      "args": [
        "run", "--locked", "--directory", "/mutlak/panodraw-mcp",
        "panodraw-mcp", "--workspace", "/mutlak/projeler"
      ]
    }
  }
}
~~~

Codex’te aynı kayıt komut satırından yapılabilir.

~~~sh
codex mcp add panodraw -- uv run --locked --directory "/mutlak/panodraw-mcp" panodraw-mcp --workspace "/mutlak/projeler"
~~~

Çekirdek yerel çalışır. Araç yanıtlarına MCP istemcisinin kendi veri politikası uygulanır. [Codex MCP kurulum kılavuzu](https://developers.openai.com/codex/mcp)

## Çalışma akışı

~~~mermaid
flowchart LR
    A["MCP istemcisi veya CLI"] --> B["Revizyonlu elektrik modeli"]
    B --> C["Bağlantı ve doğrulama"]
    C --> D["TECHNICAL PDF, DXF ve listeler"]
    D --> E["Gerçek dosyaları geri okuma"]
    E --> F["Bağımsız taslak incelemesi"]
    F -->|Açık bulgu| B
~~~

1. `project` aracında `operation: "schema"` veya `catalog` ile veri sözleşmesini açın. Yeni sembol ve kaynak uzlaştırma işlemleri için v2 proje oluşturun.
2. Kaynakları ve açık gereksinimleri kaydedin. `design` komutlarını beklenen model özetiyle bir işlem grubunda uygulayın.
3. `connectivity` ile bağlantıyı izleyin. `validate` ile belirli disiplini kontrol edin. Eksik tel numaralarını `numbering` ile verin.
4. Yeni bir `build_id` ile `drawing` çalıştırın. Oluşan dosyaları `verify` ile açıp modele göre kontrol edin.
5. `review` ile adayın bağımsız bulgularını kaydedin. RED sonrasında modeli revize edin, yeniden üretin ve ilgili maddeleri tekrar inceletin. Taslak kabulü için yapılandırılmış dış imza yetkisi gerekir.

CLI ayrıca `--input`, `--stdin` ve `--json` ile MCP’deki JSON sözleşmesini kullanır.

| Araç | İşlev |
| --- | --- |
| `project` | Proje oluşturma, durum, şema ve göç |
| `requirements` | Kararlar ve açık teknik girdiler |
| `catalog` | Şablonlar, sembol kütüphaneleri ve geometri |
| `design` | Revizyona bağlı mühendislik işlemleri |
| `connectivity` | Net ve uçtan uca bağlantı izi |
| `calculate` | Açık girdilerle motor akım tahmini |
| `numbering` | Tel ve seçilen ekipman numaraları |
| `validate` | Kapsama göre model ve doküman kontrolü |
| `drawing` | Pafta planı ve TECHNICAL çıktı paketi |
| `reports` | Mühendislik listeleri |
| `revision` | Geçmiş, fark ve yeni revizyonla geri dönüş |
| `review` | Aday manifesti, bağımsız inceleme ve tekrar sınama |
| `verify` | Arşivdeki gerçek pafta ve listelerin geri okunması |

## Önizleme durumu

- **Doğrulanan temel.** Windows ve WSL Linux’ta 145 otomatik test geçti. Her iki platformda temiz yerel kurulumdan 13 MCP aracı açıldı, çıktı üretildi ve proje yeni oturumda yeniden okundu. Son bağımsız 400 dpi katalog incelemesinde 25 sembol ailesinin 22’si tanındı.
- **Görsel hedef.** Kompakt antet, düşey çok hatlı güç devreleri, gerçek tutma kollu kumanda şemaları ve farklı pano varyantlarında otomatik yerleşim geliştirme kapsamında. Mevcut sürüm desteklenen işlev ailelerini kompoze eder ve diğer devreleri genel bağlantı görünümünde üretir.
- **Mühendislik kapsamı.** Çıktılar inceleme taslağıdır. Model kontrolü, dosya geri okuması, resmî IEC uygunluğu, donanım doğrulaması ve imalat yetkisi ayrı değerlendirilir.

| Belge | İçerik |
| --- | --- |
| [Teknik semboller](docs/technical-symbols.md) | Katalog biçimi, kaynak, port eşleme ve CAD varlıkları |
| [Proje göçü](docs/migration.md) | Sürümlü model ve ayrı hedefte kaynak uzlaştırma |
| [Doğrulama kapsamı](docs/validation.md) | Kurallar, sonuçlar ve kapsam sınırları |
| [İnceleme döngüsü](docs/review.md) | Aday manifesti, dış imza, RED ve tekrar sınama |
| [Motor karşılaştırması](docs/engine-comparison.md) | Çizim motoru araştırması ve deneyler |
| [Proje ve tanıtım özeti](docs/project-brief.md) | Doğrulanmış ürün anlatımı, örnekler ve yol haritası |

Geliştirme için `uv run --locked ruff check .`, `uv run --locked pytest -q` ve `uv build --wheel` komutlarını kullanın. [CI akışı](.github/workflows/ci.yml) Windows ve Ubuntu’da çalışır.

Kaynak kodu [Apache-2.0](LICENSE) lisanslıdır. Yazı tipleri ve çalışma zamanı bileşenleri [üçüncü taraf bildirimlerinde](THIRD_PARTY_NOTICES.md) listelenir.
