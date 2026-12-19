# Panodraw MCP ile ilk pano çiziminiz

**[Panodraw MCP · GitHub](https://github.com/ufukefekaya-tr/panodraw-mcp)** · [Hazır promptlar](promptlar.tr.md) · [Cep rehberi (PDF)](media/panodraw-baslangic-tr.pdf) · [Türkçe ana sayfa](../README.tr.md)

**Motorun U ucuna hangi tel gidiyor?** Bu rehberde iki panolu bir vakum makinesinin örnek projesini açacak, cevabı çizimde bulacak ve aynı soruyu Codex’e soracaksınız. Kod yazmanız gerekmiyor.

| Nereden başlamak istersiniz? | İlk adım |
| --- | --- |
| Telefondayım, çizimi görmek istiyorum | [Örnek PDF’yi açın](media/vacuum.pdf) ve [ilk alıştırmaya geçin](#bağlantı-alıştırması) |
| Windows bilgisayarımda kendim kuracağım | [1. Adım](#1-araçları-hazırlayın) ile başlayın |
| Codex bilgisayarımda komut çalıştırabiliyor | [Kurulumu yaptıran mesajı](promptlar.tr.md#kurulum-mesajı) kullanın |
| Örnek proje ve MCP bağlantısı hazır | [İlk soruyu sorun](#5-bağlantıyı-bir-soruyla-sınayın) |

**Panodraw** elektrik modelinden çizim ve listeler üretir. **MCP**, Codex gibi bir uygulamanın Panodraw’a soru sormasını ve araçlarını çalıştırmasını sağlayan bağlantıdır. GitHub bağlantısı programı indirmek içindir. Panodraw bilgisayarınızda çalışır.

## 1. Araçları hazırlayın

Windows’ta Başlat menüsünden **PowerShell** açın. Bu sayfadaki komutları oraya, “sohbete yazın” denilen metinleri Codex’e yapıştırın. Her komutun bitmesini bekleyin. Hata alırsanız [çözümlere](#takılırsanız) bakın.

~~~powershell
git --version
uv --version
~~~

İkisi de sürüm numarası gösteriyorsa 2. adıma geçin. Eksik olan araç için aşağıdaki ilgili satırı çalıştırın. [Git](https://git-scm.com/install/windows) projeyi indirir. [uv](https://docs.astral.sh/uv/getting-started/installation/) Python’u ve gerekli paketleri kurar.

~~~powershell
winget install --id Git.Git -e --source winget
winget install --id astral-sh.uv -e
~~~

Kurulum yaptıysanız PowerShell’i kapatıp yeniden açın ve sürümleri tekrar kontrol edin. İlk indirme için internet gerekir. Örnek çizimi üretmek için Codex, AutoCAD veya API anahtarı gerekmez.

## 2. Panodraw’ı indirin

`$HOME` Windows’taki kullanıcı klasörünüzdür. Komutta bu ifadeyi olduğu gibi bırakın. Daha önce `panodraw-mcp` klasörünü oluşturduysanız içeriğini kontrol edin. Doğru projeyse ilk satırı atlayın.

~~~powershell
git clone https://github.com/ufukefekaya-tr/panodraw-mcp.git "$HOME\panodraw-mcp"
Set-Location "$HOME\panodraw-mcp"
uv python install 3.12
uv sync --locked --python 3.12
uv run --locked panodraw --help
~~~

**Kontrol** · Ekranda `project`, `drawing` ve `reports` gibi komutlar görünmeli. Bu adım programı kurar. Çizimleri sonraki adımda ayrı bir klasöre kaydedeceksiniz.

## 3. Çizimi üretin ve açın

Aşağıdaki komut, [örnek makine tarifine](../examples/vacuum/brief.txt) göre hazırlanmış eğitim projesini oluşturur. Aynı çalışma alanında **bir kez** çalıştırın.

~~~powershell
Set-Location "$HOME\panodraw-mcp"
uv run --locked python examples/vacuum/run.py "$HOME\Panodraw-Projeler"
~~~

**Kontrol** · Örnekte `pages` değeri **14** devre paftasını, `terminals` değeri **50** klemensi gösterir. Klemens planı ve listeler eklenince birleşik PDF **36 sayfa** olur. `file_integrity` alanındaki `PASS` dosya denetiminin geçtiğini gösterir. `unresolved` altında eksik teknik veriler ve tamamlanmamış kontroller kalır.

PDF’yi açmak için aşağıdaki iki satırı çalıştırın. Ertesi gün dosyaya dönmek için de bu iki satır yeterli.

~~~powershell
$cikti = "$HOME\Panodraw-Projeler\projects\tf-vac-01\builds\technical-01"
Invoke-Item "$cikti\project.pdf"
~~~

### Bağlantı alıştırması

1. Birleşik `project.pdf` dosyasında **3. sayfayı** açın. `M1` motorunu ve üstündeki `X1:1` işaretini bulun.
2. **X1:1** üzerine tıklayın. Klemens planı **15. sayfada** açılır. Bağlantı çalışmazsa PDF’yi indirip doğrudan 15. sayfaya gidin.
3. İlk satırda pano içindeki teli ve sahaya çıkan teli ayrı ayrı okuyun. Motorun `U` ucuna giden damarı bulun. Pafta numarasına tıklayarak çizime dönün.

<details>
<summary><strong>Cevabı göster</strong></summary>

`FR1:T1` → **36** numaralı tel → `X1:1` → **37** numaralı tel → `M1:U`

Sahadaki 37 numaralı tel **W03 kablosunun 1. damarıdır**. Klemens iki ayrı fiziksel teli birleştirir. Bu yüzden aynı elektrik yolunda iki tel numarası görürsünüz.

</details>

| Çizimdeki ifade | Nasıl okunur? |
| --- | --- |
| `X1:1` | X1 klemens grubunun 1. bağlantı noktası |
| `W03 / 1` | W03 kablosunun içindeki 1. damar |
| `M1:U` | M1 motorunun U ucu |
| `KM1` | Bu örnekteki kontaktör. Güç kontakları 3., bobini 9. sayfada |

## 4. Codex’e bağlayın

Sadece PDF ve listeleri inceleyecekseniz burada durabilirsiniz. Sohbetten işlem yapmak için [Codex komut satırını](https://developers.openai.com/codex/cli/) kurun, `codex` komutuyla oturum açın ve PowerShell’e dönün. [Codex komutları](https://developers.openai.com/codex/cli/reference/) arasındaki `mcp` komutunu kullanacağız.

~~~powershell
codex --version
codex mcp list
~~~

Listede `panodraw` varsa önce `codex mcp get panodraw` ile kayıtlı klasörü kontrol edin. Çalışan bir kaydın üzerine yazmayın. **Kayıt yoksa** aşağıdaki iki satırı çalıştırın.

~~~powershell
codex mcp add panodraw -- "$HOME\panodraw-mcp\.venv\Scripts\panodraw-mcp.exe" --workspace "$HOME\Panodraw-Projeler"
codex mcp get panodraw
~~~

**Kontrol** · `enabled: true`, `transport: stdio` ve `Panodraw-Projeler` klasörünü görmelisiniz. `stdio`, Codex’in programı bilgisayarınızda başlatıp onunla doğrudan konuştuğunu anlatır. Kayıt tamamlandıktan sonra Codex’i yeniden açın.

<details>
<summary>Başka bir yerel MCP uygulaması kullanıyorum</summary>

Uygulamanız yerel komut çalıştırmayı (`stdio`) desteklemeli. Tam yolları almak için PowerShell’de çalıştırın.

~~~powershell
(Resolve-Path "$HOME\panodraw-mcp\.venv\Scripts\panodraw-mcp.exe").Path
(Resolve-Path "$HOME\Panodraw-Projeler").Path
~~~

Yeni sunucuya `panodraw` adını verin. **Komut** alanına ilk satırın sonucunu yazın. İki ayrı **argüman** ekleyin. Birincisi `--workspace`, ikincisi ikinci satırın sonucudur. Yalnızca URL isteyen bir ekrana GitHub adresini yapıştırmayın. [JSON ayarı örneği](../README.tr.md#mcp-bağlantısı)

</details>

## 5. Bağlantıyı bir soruyla sınayın

Codex’te **yeni bir sohbet** açın ve bu mesajı gönderin.

~~~text
Panodraw MCP ile tf-vac-01 projesini yalnızca oku.
Projenin adını ve toplam klemens sayısını araçtan getir.
X1:1 satırında iç tel, dış tel, kablo, damar ve hedef uç ne?
Araca erişemiyorsan dur ve sorunu söyle. Tahmin etme.
~~~

**Beklenen cevap** · “Termoplastik vakum şekillendirme”, **50 klemens** ve alıştırmadaki bağlantı. Codex’te `project` ve `reports` araçlarının çağrıldığını kontrol edin. Sadece metin cevabı bağlantıyı kanıtlamaz.

**Sıradaki adım** · [Hazır promptlardan birini seçin](promptlar.tr.md). Önce `X1:2` üzerinden kendinizi sınayın. Kendi makineniz için örnekten ayrı bir proje açın.

## Dosyalarım nerede?

3. adımdaki `$cikti` klasörünü görmek için PowerShell’de `Invoke-Item $cikti` çalıştırın.

| Aradığınız | Klasördeki dosya |
| --- | --- |
| Şema ve listeler birlikte | `project.pdf` |
| Yalnız devre paftaları ve CAD çizimleri | `TECHNICAL` klasöründe `drawing.pdf` ve `.dxf` dosyaları |
| Pano içi ve saha tarafı | `lists\terminal-plan.pdf` ve `lists\terminals.csv` |
| Malzeme, tel, kablo ve damar listeleri | `lists` klasöründe `bom.csv`, `wires.csv`, `cables.csv` ve `cores.csv` |
| PLC giriş ve çıkışları | `lists\io.csv` |

## Takılırsanız

| Belirti | Yapılacak işlem |
| --- | --- |
| `winget` bulunamadı | 1. adımdaki Git ve uv bağlantılarından Windows kurulumunu izleyin. |
| `git`, `uv` veya `codex` tanınmıyor | İlgili aracı kurduktan sonra yeni PowerShell açın ve sürümünü kontrol edin. |
| `pyproject.toml` bulunamadı | `Set-Location "$HOME\panodraw-mcp"` ile programın klasörüne dönün. |
| Proje zaten var | 3. adımdaki PDF açma komutlarını kullanın. Eski projeyi silmeyin. |
| PDF var ama sohbet projeyi bulamıyor | `codex mcp get panodraw` çıktısında `--workspace` sonrasını kontrol edin. Yol `Panodraw-Projeler` ile bitmeli. Sonuna `projects` veya proje adını eklemeyin. |
| PDF var ama teknik eksikler de var | Örnek eğitim amaçlıdır. Eksik verileri [kontrol promptuyla](promptlar.tr.md#8-dosya-ve-mühendislik-kontrolü) ayırın. |

> **Kullanım sınırı** · Bu çalışma çizim okuma ve taslak inceleme içindir. Gerçek panoda bağlantı veya enerjilendirme talimatı vermez. Özel proje verilerini sohbet uygulamasına göndermeden önce uygulamanın veri politikasını kontrol edin.
