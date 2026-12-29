<img src="docs/simge.png" width="96" align="right" alt="">

# discordpass

Türkiye'de engellenen Discord'a erişmek için yazılmış küçük bir Windows programı.

VPN aboneliği, sunucu kiralama veya sürücü kurulumu gerektirmez. Sisteme
kalıcı hiçbir şey yüklemez ve **sadece Discord bağlantılarına** dokunur —
internetin geri kalanı normal akışında devam eder.

![arayüz](docs/arayuz.png)

---

## İndirme

**[→ Son sürümü indir](https://github.com/keremkaraa/discordpass/releases/latest)**

| Dosya | Ne için |
|---|---|
| `discordpass.exe` | Programın kendisi |
| `discordpass.zip` | exe + kullanım notları — başkasına göndermek için |

## Kurulum

Kurulum yok. `discordpass.exe` dosyasını indir, istediğin klasöre koy, çift tıkla.
Python veya başka bir şey kurmana gerek yok.

İlk açılışta Windows *"Bilgisayarınızı korudu"* uyarısı verebilir. Bunun sebebi
programın dijital imzasının olmaması. **Ek bilgi → Yine de çalıştır** ile geçilir.

---

## Kullanım

### 1. Bağlan

Programı aç, **Masaüstü uygulaması** ya da **Tarayıcı** seç, **Bağlan**'a bas.

İlk bağlantıda program ağını yaklaşık 10 saniye test eder. Her internet
sağlayıcısı engellemeyi biraz farklı yapıyor; test, senin bağlantında hangi
yöntemin işe yaradığını bulup kaydeder. Sonraki açılışlarda bu adım atlanır.

| Mod | Ne yapar |
|---|---|
| **Masaüstü uygulaması** | Kurulu Discord'u açar. Discord zaten açıksa kapatıp yeniden başlatır. Her bağlantıda bir kez yönetici onayı ister; onay yalnızca `hosts` dosyasına birkaç satır yazmak içindir. |
| **Tarayıcı** | Discord'un web sürümünü Chrome, Edge ya da Brave'in ayrı bir profilinde açar. Yönetici onayı istemez. Günlük tarayıcın, sekmelerin ve oturumların etkilenmez. |

### 2. Pencereyi açık bırak

Program kapanırsa bağlantı da kesilir. Küçültüp arka planda bırakabilirsin.
Kapattığında `hosts` dosyasına yazılan satırlar ve Discord'un güncelleme ayarı
kendiliğinden geri alınır.

Ana sayfada bağlıyken şunları görürsün:

- **Gecikme, dalgalanma, kayıp:** Discord'un mesajlaşma sunucusuna iki saniyede
  bir yapılan gerçek ölçüm. Sesli sohbetteki gecikme farklı olabilir. Program
  gecikmeyi düşürmez, yalnızca gösterir.
- **Bağlantı durumu:** Güncelleyici, uygulama, mesajlaşma ve sesli sohbetten
  hangilerinin bağlandığı.

### Güncelleme

Program açılışta ve altı saatte bir GitHub'daki son sürüme bakar. Yenisi varsa
sol altta **Yeni güncelleme var** yazar. **Güncelle**'ye basınca yeni sürüm iner,
doğrulanır ve program kendini yenileyip yeniden açılır. Bağlıysan bağlantı kısa
süre kesilir ve yeni sürüm kendiliğinden yeniden bağlanır; masaüstü modunda
yönetici onayı bir kez daha sorulur.

Sen basmadan hiçbir şey inmez ya da değişmez. Bu özellik 1.2.0 ile geldi; daha
eski sürümden geçmek için yeni exe'yi bir kez elle indirmen gerekir.

### Bağlantı testi

Sağlayıcını ya da ağını değiştirdiysen soldaki **Bağlantı testi** sayfasından
testi yeniden çalıştır. Üç şeyi sırayla kontrol eder:

| Kontrol | Ne bakar |
|---|---|
| DNS sunucuları | Şifreli adres defterlerinden hangileri bu bilgisayardan çalışıyor |
| Adres kontrolü | Sağlayıcın Discord'un adresini yanlış veriyor mu |
| Bağlantı kontrolü | Doğru adrese gidince bağlantı kesiliyor mu, kesiliyorsa hangi yöntem bunu aşıyor |

Sonuçta "record:sni-mid" gibi bir ad görürsün. Bu, seçilen yöntemin adı; ne
anlama geldiği [Nasıl çalışır](#nasıl-çalışır) bölümünde anlatılıyor.

---

## Nasıl çalışır

Discord'a girmeye çalıştığında iki ayrı yerde engelleniyorsun.

### Engel 1 — Sana yanlış adres veriliyor

İnternette bir siteye girerken bilgisayarın önce "discord.com'un adresi ne?"
diye sorar. Bu soruyu sağlayıcının adres defterine sorar.

Türkiye'de bu defter değiştirilmiş: `discord.com` sorduğunda sana Discord'un
gerçek adresi yerine **engel sayfasının adresi** veriliyor. Senin bağlantında
ölçtüğümüz cevap: `195.175.254.2`.

**Çözümümüz:** Adresi sağlayıcıya hiç sormuyoruz. Google, AdGuard ve OpenDNS'in
şifreli adres defterlerine soruyoruz (DNS-over-HTTPS). Cevap şifreli geldiği
için kimse araya girip değiştiremiyor. Gerçek adresi böyle öğreniyoruz.

### Engel 2 — Bağlantı, isim okunarak kesiliyor

Gerçek adresi öğrenip doğrudan bağlanmayı denediğinde de olmuyor. Çünkü
bağlantının ilk anında, henüz şifreleme başlamadan, bilgisayarın karşı tarafa
**hangi siteye bağlanmak istediğini açık yazıyla söylüyor.** Buna SNI deniyor ve
bu kısım şifresiz gitmek zorunda.

Yol üstündeki denetim cihazı (DPI) bu yazıda `discord.com` ifadesini görüyor ve
bağlantıyı anında kesiyor.

**Çözümümüz:** O ismi tek parça hâlinde göndermiyoruz. Bağlantı isteğini ismin
tam ortasından ikiye bölüp iki ayrı parça olarak yolluyoruz:

```
Normal gönderim:     [ ... discord.com ... ]        → denetim görür, keser

Bizim gönderimimiz:  [ ... disc ]                   → eşleşme bulunamaz
                     [ ord.com ... ]
```

Bir mektubun zarfındaki adı ikiye bölüp iki ayrı zarfta göndermek gibi. Postane
zarfların üstünde aradığı ismi bulamıyor, ama alıcı iki parçayı birleştirip
neyin ne olduğunu anlıyor.

Discord'un sunucusu bu iki parçayı standartlara uygun şekilde birleştiriyor —
protokol buna zaten izin veriyor. Aradaki denetim cihazı ise genellikle
birleştirmiyor, çünkü onun işi tek tek paketlere bakmak.

### Neden sürücü kurmuyoruz

Benzer araçlar (GoodbyeDPI gibi) bilgisayarın tüm ağ trafiğini yakalamak için
çekirdek seviyesinde bir sürücü kurar. Bizim buna ihtiyacımız yok, çünkü
bağlantıyı zaten kendimiz kuruyoruz — Discord bize bağlanıyor, biz sunucuya
bağlanıyoruz. Aradaki verinin nasıl gönderileceğine kendimiz karar veriyoruz.

Bu yüzden yönetici hakkı yalnızca masaüstü modunda ve yalnızca `hosts` dosyası
için gerekiyor. Pencerenin kendisi ve Discord yönetici olarak çalışmaz.

### Şifrelemeye dokunuyor muyuz?

Hayır. Program bağlantıyı açıp içine bakmıyor; sadece ilk isteğin **hangi siteye**
gittiğini okuyup baytları parçalara bölerek iletiyor. Şifreleme uçtan uca senin
bilgisayarınla Discord arasında kalıyor ve sertifika doğrulaması gerçek Discord
sunucusuna karşı yapılıyor. Testte dönen sertifikalar `*.discord.com`,
`*.discordapp.com` ve `*.discord.gg` — yani araya girilmiyor.

Tek istisna Discord'un **güncelleme dosyaları**. Onları program indirir, sunucunun
sertifikasını doğrular ve bilgisayarının içinden Discord'a verir (nedeni
[aşağıda](#güncelleme-köprüsü)). Hesabın, mesajların ve sesin bu yoldan geçmez.

Discord dışındaki hiçbir adres bu programdan geçmiyor; `google.com` veya
`notdiscord.com` gibi adresler doğrudan gidiyor.

---

## Sorun giderme

**"Hiçbir yöntem bu bağlantıda işe yaramadı"**
Testin denediği yöntemlerin hiçbiri işe yaramadıysa engelleme sende daha derinde
uygulanıyor demektir (adres bazlı engelleme). Bu durumda yerel çözüm yetmez;
VPN ya da yurt dışında kendi sunucun üzerinden tünel gerekir.

**Masaüstü Discord "Checking for updates" ya da "Update failed" ekranında kalıyor**
Discord'u programdan **Masaüstü uygulaması** moduyla aç. Sürümün 1.2.1'den eskiyse
güncelle: eski sürümler güncelleyicinin yanıtını okuyan hatlarda bu ekranı
geçemiyordu. Sürmesi hâlinde **Kayıtlar → Kopyala** ile kayıtları al; Discord'un
kendi güncelleme günlüğünün son satırları da içinde olur.

**Sesli sohbet bağlanmıyor**
Discord açıkken güncellendiyse program bunu haber verir. **Discord'u yeniden
başlat** düğmesine bir kez bas.

**"443 numaralı port kullanımda"**
443 portunu başka bir program kullanıyor: IIS, VMware ya da başka bir engel aşma
aracı. Onu kapatıp yeniden dene.

**"Windows hosts kaydını dikkate almıyor"** (Kayıtlar sayfasında)
Açık bir VPN ya da DNS programı adres çözümünü kendi üzerine almış. Kapatıp
yeniden bağlan.

**Oyunda arada bir ping sıçrıyor**
Sürümün 1.3.0'dan eskiyse güncelle: Discord bir video ya da güncelleme indirirken
hattı dolduruyor, oyun da bundan etkileniyordu. Sürerse **Kayıtlar** sayfasındaki
"Gecikme sıçradı" satırlarına bak. O sırada Discord veri aktarmıyorsa neden
başkadır: hattı kullanan başka bir program ya da cihaz, Wi-Fi veya Discord'daki
ekran paylaşımı. Ses ve ekran paylaşımı bu programdan geçmez.

**Discord'a hiç erişemiyorum**
Bilgisayar bağlantı açıkken aniden kapandıysa `hosts` kayıtları kalmış olabilir.
Programı aç; kalan kayıt varsa üstte bir uyarı çıkar, **Temizle**'ye bas. Komut
satırından: `python -m discordpass hosts --kaldir`

**Güncelleme kurulamıyor**
Program, yazma izni olmayan bir klasörde (örneğin `Program Files`) duruyorsa
kendini değiştiremez. Başka bir klasöre taşı ya da yeni sürümü
[indirme sayfasından](https://github.com/keremkaraa/discordpass/releases/latest)
al. Kurulum yarıda kalırsa eski sürüm yerinde kalır.

**Antivirüs uyarı veriyor**
Tek dosya hâlinde paketlenmiş Python programlarında yaygın bir yanlış alarm.
Kaynak kodun tamamı bu depoda; istersen exe yerine kaynaktan çalıştırabilirsin.

---

## Kaynaktan çalıştırma

Python 3.10+ yeterli, ek paket gerekmez (yalnızca standart kütüphane).

```bash
python -m discordpass arayuz
```

Komut satırını tercih edersen:

| Komut | İşlevi |
|---|---|
| `python -m discordpass arayuz` | Grafik arayüz |
| `python -m discordpass baslat` | Test + masaüstü Discord (yönetici onayı ister) |
| `python -m discordpass tarayici` | Tarayıcıda Discord web |
| `python -m discordpass teshis` | Engeli ölçer, ayarları seçer |
| `python -m discordpass dogrula` | Seçili yöntem çalışıyor mu |
| `python -m discordpass proxy` | Yalnızca SOCKS5 proxy |
| `python -m discordpass hosts --kaldir` | hosts kayıtlarını temizler |
| `python -m discordpass pac` | Tarayıcı için PAC dosyası üretir |
| `python -m discordpass ayar` | Ayarları gösterir |

Eski `sistem` komutu da duruyor ve `baslat` ile aynı işi yapıyor.

Testler:

```bash
python -m unittest
```

Kendi exe'ni derlemek için:

```bash
pip install pyinstaller
python -m PyInstaller --noconsole --onefile --icon simge.ico --name discordpass discordpass_app.py
```

Simgenin çizimi `widgets.py` içindeki `LOGO` köşelerinden gelir. Değiştirirsen
`python araclar/simge_yap.py` ile `simge.ico` dosyasını yeniden üret.

---

## Teknik ayrıntılar

<details>
<summary>İleri seviye — açmak için tıkla</summary>

### Parçalama yöntemleri

Test bunları sırayla dener, en çok adreste çalışanı seçer ve kaydeder. Bağlıyken
bir adreste seçili yöntem sonuç vermezse o adres için diğerleri kendiliğinden
denenir ve çalışan hatırlanır:

| Yöntem | Ne yapar |
|---|---|
| `record:sni-mid` | ClientHello, SNI'nin ortasından iki ayrı TLS record'una bölünür |
| `record:shred:4` | SNI bölgesi 4 baytlık ayrı record'lara ufalanır |
| `record:1` | İlk record yalnızca 1 bayt taşır |
| `tcp:sni-mid` | Tek record, SNI ortasından iki TCP segmentine bölünür |
| `tcp:sni-split` | SNI kendi TCP segmentine izole edilir |
| `tcp:shred:2` | SNI bölgesi 2 baytlık TCP yazımlarına ufalanır |
| `tcp:split:1` / `tcp:split:3` | Sabit offsetten bölme |
| `direct` | Müdahale yok (yalnızca DoH devrede) |

Asıl kullanılan `record:*` ailesi TCP değil **TLS record** seviyesinde böler.
Bu önemli: bir DPI kutusu TCP segmentlerini yeniden birleştirse bile, SNI'yi
bulmak için TLS record sınırlarını anlayıp iki record'un gövdesini de
birleştirmesi gerekir — bu çok daha az yaygın.

### DNS-over-HTTPS çözücüleri

Her DoH sunucusu bu araçla çalışmaz. İki şart var:

- **HTTP/1.1 kabul etmeli.** Python'un `http.client`'ı HTTP/2 konuşmaz; Quad9
  RFC 8484 §5.2'ye dayanarak HTTP/2 zorunlu tutar ve `505` döner.
- **Sertifikasında IP-SAN olmalı** ve zinciri yerel kök deposundan
  doğrulanabilmeli. Cloudflare'ın `1.1.1.1` zinciri bazı Windows kurulumlarında
  `unable to get local issuer certificate` verir.

Referans makinede ölçülen: `8.8.8.8`, `8.8.4.4`, `94.140.14.14`, `208.67.222.222`
çalışıyor; Cloudflare ve Quad9 çalışmıyor. `teshis` bunu ölçüp yanıt süresine
göre sıralayarak kaydeder. Sertifika doğrulaması **kapatılmaz**.

Çözücüye doğrudan IP ile bağlanılır; Python IP adresleri için SNI uzantısı
göndermediğinden hangi alan adını sorduğumuz görünmez.

### İki yönlendirme yolu

**SOCKS5** — Chromium `--proxy-server=socks5://` ile başlatıldığında alan adı
çözümlemesini de proxy'ye devreder, bu yüzden DNS'i biz hallederiz. Tarayıcı modu
yalnızca bunu kullanır.

**hosts + saydam dinleyici** — Masaüstü Discord'un güncelleyicisi Chromium değil,
ayrı bir modüldür ve bu bayrağı görmez. Aralık 2026'da çıkan 1.0.9273 sürümünden
beri `HTTP_PROXY` / `HTTPS_PROXY` değişkenlerini de okumuyor. hosts yönlendirmesi
bütün katmanları yakalar.

Masaüstü modu **ikisini birlikte** kullanır:

| Trafik | Yol |
|---|---|
| Güncelleyici (`updates.discord.com`, `*.dl2.discordapp.net`) | güncelleme köprüsü; kurulamazsa hosts |
| Uygulama, mesajlaşma, görseller | SOCKS5; Discord kendini yeniden başlatırsa hosts |
| Bölgesel ve ses sunucuları (`gateway-*.discord.gg`, `*.discord.media`) | SOCKS5 |

Son satırdaki adlar değişken olduğu ve hosts dosyası joker karakter
desteklemediği için tek tek yazılamaz. Ses verisinin kendisi UDP ile gider, ama
ses oturumu TLS üzerinden kurulur; bayrak bu yüzden gerekli. Discord güncellenip
kendini yeniden başlatırsa bayrağı kaybeder, program da bunu fark edip bir kez
yeniden başlatmanı önerir.

### Güncelleme köprüsü

Discord'un penceresi TLS 1.3 konuşur, güncelleyicisi ise (`updater.node`) Windows
11'de bile yalnızca **TLS 1.2**. TLS 1.2'de sunucunun sertifikası, yani
`discord.com` adı, şifresiz gider. Bazı hatlarda denetim cihazı bu yanıtı okuyup
bağlantıyı dondurur. İlk isteği bölmek burada işe yaramaz, çünkü ad isteğimizde
değil yanıttadır. Güncelleyici zaman aşımına da uğramadığı için Discord
"Checking for updates" ekranında kalır; tarayıcı aynı hatta sorunsuz çalışır.

`bridge.py` bu yüzden yalnızca `127.0.0.1` üzerinde küçük bir sunucu açar.
Güncelleyicinin isteğini düz HTTP ile alır, gerçek sunucuya **TLS 1.3** ile ve
sertifikasını doğrulayarak iletir. Paketlerin SHA-256 özetleri listede durur,
Discord indirdiğini onlarla karşılaştırır.

Bağlıyken Discord'un `%APPDATA%\discord\settings.json` dosyasına iki ayar yazılır,
bağlantı kesilince silinir:

| Ayar | Ne için |
|---|---|
| `NEW_UPDATE_ENDPOINT` | Güncelleyiciye köprünün adresini söyler |
| `DESKTOP_TTI_UPDATE_CHECK_DEADLINE_MS` | Güncelleme listesi yine de alınamazsa Discord'un beklemeyi bırakıp son kurduğu sürümle açılmasını sağlar |

Program çökerse bu ayarlar kalabilir; bir sonraki açılışta silinir.

### Oyunun gecikmesini korumak

Modem, hatta sığmayan paketleri sıraya dizer. Discord tam hızda bir dosya
indirirken bu sıra yüzlerce milisaniyeye çıkar ve oyunun paketleri de içinde
bekler. Discord'un indirdikleri programın içinden geçtiği için `pacer.py` büyük
aktarımları gecikmeye göre yürütür: aktarım sürerken gecikmeyi saniyede birkaç kez
ölçer, yükselmeye başlayınca yavaşlar, düşünce hızlanır. Mesajlar ve küçük
istekler bekletilmez.

Taklit hatlarda, 12 MB'lık bir indirme sürerken oyunun gecikmesi (boşta 21 ms):

| Hat | Önce: ortanca / en kötü | Şimdi: ortanca / en kötü | İndirme hızı |
|---|---|---|---|
| 20 Mbit/s | 156 / 278 ms | 24 / 64 ms | 19 → 16 Mbit/s |
| 8 Mbit/s | 319 / 421 ms | 28 / 113 ms | 8 → 6 Mbit/s |

### hosts güvenlik ağı

hosts kayıtları dururken dinleyici çalışmazsa Discord'a hiç erişilemez. Bu yüzden
kayıtları arayüz değil, yönetici onayıyla açılan ayrı ve küçük bir süreç (bekçi)
yazar. Bekçi arayüzü izler; arayüz kapansa, çökse ya da Görev Yöneticisi'nden
sonlandırılsa bile kayıtları siler. Yalnızca bilgisayarın aniden kapanması
kayıtları geride bırakabilir; bir sonraki açılışta program bunu görüp temizlemeyi
önerir.

hosts'un yedeği `hosts.discordpass-yedek` olarak alınır, yazılanlar iki işaret
satırı arasında tutulur ve dosyanın geri kalanına baytı baytına dokunulmaz.

### Güncelleme ve sürüm yayınlama

`updater.py` GitHub'ın `releases/latest` yanıtını okur. Yeni exe yalnızca bu
deponun indirme adresinden alınır ve GitHub'ın bildirdiği SHA-256 özetiyle
tutmazsa kurulmaz. Çalışan exe `discordpass.exe.eski` adına alınır, yenisi yerine
konup başlatılır; açılamazsa eskisi geri gelir. Exe imzalı olmadığı için güven,
bu GitHub hesabının güvenliği kadardır.

Programların görebileceği bir güncelleme yayınlamak için:

1. `discordpass/__init__.py` içindeki `__version__` değerini artır, `main`'e gönder.
2. GitHub'da aynı numarayla etiketlenmiş (örneğin `v1.3.0`) bir yayın oluştur.

Exe'yi elle eklemek gerekmez. `.github/workflows/derle.yml` yayın açılınca testleri
Windows'ta çalıştırır, exe'yi derler ve birkaç dakika içinde `discordpass.exe` ile
`discordpass.zip` dosyalarını yayına ekler. Etiket ile `__version__` uyuşmazsa
durur. Dosyaları var olan bir yayına yeniden eklemek için: **Actions → derle → Run
workflow**.

Taslak ve ön sürüm (pre-release) olarak işaretlenen yayınlar kullanıcılara
gösterilmez. Depo herkese açık olmalıdır.

### Dosya yapısı

```
discordpass/
  config.py      ayarlar, hedef alan adları, yöntem listesi
  doh.py         DNS-over-HTTPS çözücü (kendi DNS wire-format kodlayıcısı)
  tlsutil.py     ClientHello ayrıştırma + parçalama yöntemleri
  relay.py       ortak motor: sunucuya bağlanma, yöntem değiştirme, aktarım
  pacer.py       büyük aktarımların hızını gecikmeye göre ayarlar
  proxy.py       SOCKS5 sunucusu
  sniproxy.py    443/80 saydam SNI yönlendiricisi
  bridge.py      güncelleyici için yerel TLS 1.3 köprüsü
  roots.py       köprünün kullandığı kök sertifikalar
  hostsfile.py   hosts dosyası yönetimi
  guard.py       hosts kayıtlarını yazıp silen yetkili bekçi süreci
  launcher.py    Discord/tarayıcı başlatma, PAC üretimi
  session.py     bir bağlantının bütün adımları, gecikme ölçümü
  probe.py       test ve otomatik yöntem seçimi
  updater.py     yeni sürüm denetimi ve programın kendini güncellemesi
  widgets.py     arayüzün çizimi ve bileşenleri
  gui.py         arayüzün akışı
  __main__.py    komut satırı arayüzü
tests/               motor, oturum ve güncelleyici testleri (sahte sunuculara karşı)
discordpass_app.py   exe giriş noktası
simge.ico            exe simgesi (araclar/simge_yap.py üretir)
```

</details>

---

## Yasal not

Discord'a erişim Türkiye'de mahkeme kararıyla engellenmiştir. Bu araç kendi
hesabına erişmen için yazılmıştır; engelin hukuki durumu ve kişisel sorumluluk
kullanıcıya aittir.
