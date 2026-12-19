# Panodraw MCP için 12 hazır prompt

**[Panodraw MCP · GitHub](https://github.com/ufukefekaya-tr/panodraw-mcp)** · [Windows kurulumu](kurulum.tr.md) · [Örnek çizim (PDF)](media/vacuum.pdf) · [Cep rehberi (PDF)](media/panodraw-baslangic-tr.pdf)

**Prompt**, sohbet ekranına yazdığınız iş tarifidir. Aşağıdaki kutulardan birini kopyalayıp Panodraw’a bağlı Codex’e veya başka bir yerel MCP istemcisine yapıştırın. Her kutu ayrı bir mesajdır. PowerShell’e yapıştırmayın.

| Hedefiniz | Nereden başlayın? |
| --- | --- |
| Kurulumu bilgisayarımdaki asistana yaptırmak | [Kurulum mesajı](#kurulum-mesajı) |
| Ders çalışmak ve çizimi okumak | [1–3 · Şema okuma](#şema-okuma) |
| Klemens, valf, PLC ve malzeme listesi incelemek | [4–8 · Teknik inceleme](#teknik-inceleme) |
| Kendi makinemin taslağını hazırlamak | [9–10 · Yeni proje](#yeni-proje) |
| Yarım kalan işe dönmek ve iki sürümü karşılaştırmak | [11–12 · Revizyon](#revizyon) |

## Kurulum mesajı

Bu ek mesajı **bilgisayarınızda komut çalıştırabilen** bir asistana verin. Sadece internetten cevap veren bir sohbet uygulaması yerel kurulum yapamaz. Komutları kendiniz girmek için [adım adım rehberi](kurulum.tr.md) izleyin.

~~~text
Windows bilgisayarıma Panodraw MCP kurmak istiyorum.
Kaynak https://github.com/ufukefekaya-tr/panodraw-mcp
Önce bu repodaki docs/kurulum.tr.md dosyasını oku.
Git, uv, Python 3.12 ve Codex komutunu kontrol et. Sistemime
yeni bir program kurman gerekirse önce hangisi olduğunu söyle.
Mevcut klasörlerimi, projelerimi ve MCP kayıtlarımı koru.
Programı kullanıcı klasörümde panodraw-mcp içine kur.
Projeler için Panodraw-Projeler klasörünü kullan.
tf-vac-01 yoksa vakum örneğini üret. Varsa yeniden oluşturma.
Codex’e panodraw adıyla yerel bağlantıyı ekle. Aynı ad varsa
ayarını değiştirmeden göster. PDF yolunu ve denetim sonucunu ver.
Yeni sohbette bağlantıyı nasıl sınayacağımı tek cümleyle anlat.
~~~

## Şema okuma

**1–8** için [kurulum rehberindeki](kurulum.tr.md) `tf-vac-01` örneği gerekir. Bu bir eğitim projesidir. Çizime bakarak çalışın. Gerçek bir panoya müdahale etmeyin.

### 1. İlk kez pafta okuyorum

~~~text
Panodraw MCP ile tf-vac-01 projesini yalnızca oku.
M1 vakum pompasını çizimde nasıl bulacağımı anlat.
FR1, X1 ve M1 ne işe yarıyor? Her birini bir cümleyle açıkla.
Ardından X1:1 satırını klemens listesinden getir.
İç ve dış tel numaralarını göster. Veriye ulaşamazsan dur.
~~~

**Kendinizi kontrol edin** · `X1:1` klemensinin pano tarafında **36**, saha tarafında **37** yazmalı. [Paftada adım adım izleyin](kurulum.tr.md#bağlantı-alıştırması).

### 2. Kontaktörün bobini ve kontakları neden ayrı sayfalarda?

~~~text
Panodraw MCP ile tf-vac-01 projesini değiştirmeden incele.
KM1 kontaktörünün bobini ile güç kontaklarını bul.
Hangisi kumanda sinyalini alıyor, hangisi motor akımını taşıyor?
İkisini aynı cihazla ilişkilendiren işareti çizimden göster.
Pafta numarasını doğrulayamazsan bunu açıkça söyle.
Sonunda cevabını bekleyeceğin tek bir soru sor.
~~~

[Kontak görseli](media/showcase/02-kontaktor.png) · [Bobin görseli](media/showcase/03-bobin.png) · [Birleşik PDF](media/vacuum.pdf) içinde 3. ve 9. sayfaları karşılaştırın.

### 3. Sınav öncesi alıştırma

~~~text
Panodraw MCP ile tf-vac-01 klemens listesini oku. Değişiklik yapma.
X1:2 üzerinden giden devreyi kullanarak bana üç kısa soru sor.
Sırayla iç teli, kablo damarını ve motor ucunu sor.
Her sorudan sonra cevabımı bekle. Yanlışsa önce küçük bir ipucu ver.
En sonunda gerçek klemens satırını göster ve hatamı açıkla.
~~~

<details>
<summary>Cevap anahtarı</summary>

`FR1:T2` → tel **41** → `X1:2` → tel **42** → `M1:V`. Saha tarafında **W03 kablosunun 2. damarı** kullanılmıştır.

</details>

## Teknik inceleme

### 4. Motor kablosunu iki yönde takip et

~~~text
Panodraw MCP ile tf-vac-01 projesini yalnızca oku.
W03 kablosunun tüm damarlarını klemens ve tel listeleriyle karşılaştır.
Her damar için pano içindeki uç, iç tel, klemens, dış tel ve
motor ucunu aynı satıra yaz. Varsa PE satırını da göster.
Bir satırı örnek alarak motordan panoya doğru geri oku.
Listeler uyuşmuyorsa iki kaydı da göster. Değişiklik yapma.
~~~

### 5. Valfin gidiş ve dönüşünü bul

~~~text
Panodraw MCP ile tf-vac-01 projesinde YV1 valf bobinini incele.
A1 ve A2 uçları hangi klemenslere gidiyor?
Klemens, tel numarası, kablo ve damar için iki satırlık tablo ver.
Bilgileri tel ve klemens raporlarından doğrula. Projeyi değiştirme.
Sadece çizimdeki bağlantıyı anlat. Arıza teşhisi yapma.
~~~

**Kontrol** · Örneğin 10. sayfasında `YV1`, `W09` ve **139 / 140** numaralı telleri arayın. [Valf görselini açın](media/showcase/04-valf.png).

### 6. PLC giriş ve çıkışlarını öğren

~~~text
Panodraw MCP ile tf-vac-01 projesinin I/O raporunu oku.
DI, DO, AI ve AO kısaltmalarını sade Türkçeyle açıkla.
Her tür için projede varsa birer örnek seç. Kanal adını,
sinyal yönünü ve bağlı cihazı göster. Eksik türü belirt.
PLC adresi boşsa “adres belirtilmemiş” yaz. Adres atama.
~~~

**İpucu** · DI ve DO sayısal giriş ve çıkış, AI ve AO analog giriş ve çıkış anlamına gelir. `PLC:DI01` gibi bir kanal etiketi tek başına PLC yazılımındaki adresi doğrulamaz.

### 7. Malzeme listesindeki eksikleri bul

~~~text
Panodraw MCP ile tf-vac-01 projesinin malzeme listesini (BOM) oku.
Motor, kontaktör ve valfleri cihaz etiketi, açıklama ve adetle göster.
Üreticisi veya ürün kodu eksik olanları ayrıca listele.
Mükerrer saymadığını kontrol et. Fiyat veya ürün kodu uydurma.
Sonunda satın alma öncesi sormam gereken üç soruyu yaz.
Projede değişiklik yapma.
~~~

### 8. Dosya ve mühendislik kontrolü

~~~text
Panodraw MCP ile tf-vac-01 projesinin technical-01 çıktısını incele.
verify ile dosyaları kontrol et. Çıktı güncel modele mi ait?
validate ile tüm kontrol sonuçlarını oku. Dosya sonucunu ayrı yaz.
Başarısız olanlar ile hiç çalıştırılmamış kontrolleri ayrı göster.
Önce üç önemli eksiği sade Türkçeyle açıkla. Her biri için
hangi belgeye veya bilgiye ihtiyaç olduğunu belirt.
Projeyi değiştirme ve imalat onayı verme.
~~~

| Sonuç | Anlamı |
| --- | --- |
| `PASS` | İlgili kontrol geçti. |
| `FAIL` | Kontrol bir sorun buldu. |
| `NOT_RUN` | Kontrol yapılmadı. |
| `NOT_APPLICABLE` | Kontrol bu kapsam için geçerli değil. |

Bir PDF’nin dosya kontrolünü geçmesi panonun güvenli olduğunu kanıtlamaz.

## Yeni proje

**9 ve 10’u sırayla kullanın.** Bu örnekte proje adı `pompa-ders-01`. Kendi makineniz için iki kutudaki adı ve makine tarifini birlikte değiştirin. Bir bilgiyi bilmiyorsanız “bilmiyorum” yazın.

### 9. İsteğimi netleştir

~~~text
Panodraw MCP ile pompa-ders-01 adlı yeni bir eğitim projesi başlat.
Aynı ad varsa dur. Mevcut bir projeyi değiştirme.
Bir üç fazlı pompa motoru, Başlat ve Durdur butonları istiyorum.
Başlat bırakıldığında motorun çalışmaya devam etmesini,
Durdur'a basılınca çalışmanın kesilmesini istiyorum.
İsteğimi v2 projesine doğrudan yol verme talebi olarak kaydet.
Henüz devre çizme.
Besleme, kumanda, koruma ve güvenlik için hangi bilgiler eksik?
Her seferinde en fazla üç soru sor. Her sorunun nedenini açıkla.
Bilmediğim değerleri açık bırak. Cevaplarımı bekle.
~~~

**Nasıl cevap verilir?** “Motor etiketinin fotoğrafı var. Kumanda gerilimini bilmiyorum. Koruma cihazını henüz seçmedik.” Fotoğrafı paylaşacaksanız özel bilgileri kapatın. Okunmayan değerleri doğrulanmış saymayın.

### 10. Yanıtlarımdan inceleme çizimi üret

~~~text
Panodraw MCP ile pompa-ders-01 projesini aç ve cevaplarımı kontrol et.
Doğrudan yol verme şablonunun bu isteğe uyup uymadığını incele.
Önce doğrulanan bilgileri ve açık soruları ayır.
Zorunlu bilgi eksikse dur ve onu sor. Üretici pini, sigorta değeri
ve kablo kesiti tahmin etme. Yeterli bilgi varsa planı bana göster.
Onayım sonrasında güncel revizyonla güç ve kumanda devrelerini kur.
Telleri numaralandır, bağlantıları denetle, yeni çıktı adı kullan.
PDF, DXF, klemens ve malzeme listelerini üretip dosyaları doğrula.
Dosya yollarını ve açık kalan kontrolleri ayrı yaz.
~~~

[Doğrudan yol verme şablonunun kapsamı](direct-start.md) bağımsız motorlarla sınırlıdır. Ters yön, acil durdurma veya güvenlik kumandası bu örnekle çözülmüş sayılmaz.

## Revizyon

### 11. Yeni sohbette kaldığım yerden devam et

~~~text
Panodraw MCP ile pompa-ders-01 projesini yalnızca oku.
Önceki sohbete ihtiyaç duymadan proje kaydından özet çıkar.
Son revizyonu, verdiğim kararları ve cevapsız soruları göster.
Varsa son çizimin güncel modele ait olup olmadığını doğrula.
Kayıtta bulamadığın bilgileri belirt. Bir sonraki adımı öner ve bekle.
~~~

### 12. Revizyonda hangi tel numaraları değişti?

~~~text
Panodraw MCP ile pompa-ders-01 projesinin geçmişini oku.
Son iki revizyonu karşılaştır. İki revizyon yoksa dur.
Telleri kalıcı kimliğine göre eşleştir. Eklenen, silinen ve
numarası değişen telleri ayrı göster. Numarası aynı kalanları say.
Aynı karşılaştırmayı klemens ve kablo listeleri için de yap.
Önceki ve yeni değerleri yan yana göster. Geri yükleme yapma.
~~~

---

**Kendi promptunuzu yazarken** şu sırayı izleyin. Projeyi belirtin, işi tarif edin, hangi bilgilerin eksik olduğunu yazın ve görmek istediğiniz çıktıyı söyleyin. Sadece bilgi istiyorsanız “projeyi değiştirme” ekleyin.

[Kuruluma dön](kurulum.tr.md) · [Panodraw MCP](https://github.com/ufukefekaya-tr/panodraw-mcp)
