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

### 1. Önce TEŞHİS

Programı aç ve **ilk iş TEŞHİS düğmesine bas.**

Bu adım atlanmamalı. Her internet sağlayıcısı engellemeyi biraz farklı yapıyor;
teşhis senin bağlantında tam olarak neyin engellendiğini ölçüyor ve hangi
yöntemin işe yaradığını bulup kaydediyor. Yaklaşık 10 saniye sürüyor ve bir kez
yapman yeterli.

Teşhis üç şeyi sırayla kontrol eder:

| Kontrol | Ne bakar |
|---|---|
| DNS sunucuları | Şifreli adres defterlerinden hangileri bu bilgisayardan çalışıyor |
| Adres kontrolü | Sağlayıcın Discord'un adresini yanlış veriyor mu |
| Bağlantı kontrolü | Doğru adrese gidince bağlantı kesiliyor mu, kesiliyorsa hangi yöntem bunu aşıyor |

Sonuçta "record:sni-mid çalışıyor" gibi bir satır görürsün. Bu, seçilen yöntemin
adı — ne anlama geldiğini aşağıdaki [Nasıl çalışır](#nasıl-çalışır) bölümünde
anlattım.

### 2. Mod seç ve bağlan

**TARAYICI** — Yönetici hakkı istemez. Chrome'u ayrı bir profille açar ve
Discord'un web sürümüne girer. Günlük tarayıcın, açık sekmelerin ve oturumların
hiç etkilenmez. Sesli sohbet dahil her şey çalışır. Çoğu kişi için yeterli.

**SİSTEM** — Masaüstü Discord uygulaması için. Yönetici hakkı ister (yalnızca
`hosts` dosyasına birkaç satır yazmak için). Program bunu fark edip yetki
istemini kendisi açar.

Mod seçtikten sonra **BAĞLAN**'a bas. Discord açılır.

### 3. Pencereyi açık bırak

Program kapanırsa bağlantı da kesilir. Küçültüp arka planda bırakabilirsin.

SİSTEM modunda pencereyi kapattığında `hosts` dosyasına yazılan satırlar
otomatik temizlenir.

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

Bu yüzden yönetici hakkı yalnızca SİSTEM modunda ve yalnızca `hosts` dosyası
için gerekiyor.

### Şifrelemeye dokunuyor muyuz?

Hayır. Program bağlantıyı açıp içine bakmıyor; sadece ilk isteğin **hangi siteye**
gittiğini okuyup baytları parçalara bölerek iletiyor. Şifreleme uçtan uca senin
bilgisayarınla Discord arasında kalıyor ve sertifika doğrulaması gerçek Discord
sunucusuna karşı yapılıyor. Testte dönen sertifikalar `*.discord.com`,
`*.discordapp.com` ve `*.discord.gg` — yani araya girilmiyor.

Discord dışındaki hiçbir adres bu programdan geçmiyor; `google.com` veya
`notdiscord.com` gibi adresler doğrudan gidiyor.

---

## Sorun giderme

**"Çalışan strateji bulunamadı"**
Teşhis denediği yöntemlerin hiçbiri işe yaramadıysa engelleme sende daha derinde
uygulanıyor demektir (adres bazlı engelleme). Bu durumda yerel çözüm yetmez;
yurt dışında kendi sunucun üzerinden tünel gerekir.

**Masaüstü Discord "Update failed" ekranında takılıyor**
SİSTEM modunda aç. Discord ilk açılışta modüllerini indirirken normal proxy
ayarını kullanmayan bir kod yolundan geçiyor; SİSTEM modu bunu da yakalıyor.

**"Port açılamadı"**
Başka bir discordpass penceresi açıktır, ya da 443/80 portunu başka bir program
kullanıyordur.

**Discord'a hiç erişemiyorum, program da açılmıyor**
SİSTEM modunda bilgisayar aniden kapandıysa `hosts` kayıtları kalmış olabilir.
Programı yönetici olarak açıp **HOSTS TEMİZLE**'ye bas. Komut satırından:
`discordpass hosts --kaldir`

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
| `python -m discordpass teshis` | Engeli ölçer, ayarları seçer |
| `python -m discordpass tarayici` | Proxy + tarayıcıda Discord web |
| `python -m discordpass sistem` | hosts + saydam dinleyici + Discord (yönetici) |
| `python -m discordpass baslat` | Teşhis + SOCKS5 proxy + Discord |
| `python -m discordpass dogrula` | Seçili yöntem çalışıyor mu |
| `python -m discordpass hosts --kaldir` | hosts kayıtlarını temizler |
| `python -m discordpass pac` | Tarayıcı için PAC dosyası üretir |
| `python -m discordpass ayar` | Ayarları gösterir |

Kendi exe'ni derlemek için:

```bash
pip install pyinstaller
python -m PyInstaller --noconsole --onefile --name discordpass discordpass_app.py
```

---

## Teknik ayrıntılar

<details>
<summary>İleri seviye — açmak için tıkla</summary>

### Parçalama yöntemleri

`teshis` bunları sırayla dener, ilk çalışanı seçer ve kaydeder:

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

**SOCKS5 (tarayıcı modu)** — Chromium `--proxy-server=socks5://` ile
başlatıldığında alan adı çözümlemesini de proxy'ye devreder, bu yüzden DNS'i
biz hallederiz.

**hosts + saydam dinleyici (sistem modu)** — Discord'un modül indirmesi Node.js
katmanında yapılır ve Chromium'un `--proxy-server` bayrağını görmez; engelli bir
ağda uygulama "Update failed" ekranında takılır ve Electron hiç başlamaz. hosts
yönlendirmesi tüm katmanları yakalar. Bu modda Discord'a proxy bayrağı
**verilmez** — verilirse boş bir porta bağlanıp `ERR_PROXY_CONNECTION_FAILED`
alır.

### hosts güvenlik ağı

hosts kayıtları dururken dinleyici çalışmazsa Discord'a hiç erişilemez. Temizlik
üç yola bağlı: normal çıkış (`atexit`), `Ctrl+C`, ve konsol penceresinin çarpı
ile kapatılması (`SetConsoleCtrlHandler`). Kayıt geride kalırsa diğer komutlar
açılışta uyarır. hosts'un yedeği `hosts.discordpass-yedek` olarak alınır ve
yazılanlar iki işaret satırı arasında tutulur.

### Kapsam dışı

hosts dosyası joker karakter desteklemediği için sabit alan adları tek tek
yazılır. Sesli sohbet sunucuları (`*.discord.media`) dinamik üretildiğinden bu
listeye giremez; ancak onlar UDP üzerinden ve SNI taşımadan konuşur, yani DPI'ın
yakalayacağı bir şey yoktur.

### Dosya yapısı

```
discordpass/
  config.py      ayarlar, hedef alan adları, yöntem listesi
  doh.py         DNS-over-HTTPS çözücü (kendi DNS wire-format kodlayıcısı)
  tlsutil.py     ClientHello ayrıştırma + parçalama yöntemleri
  proxy.py       SOCKS5 sunucusu ve bağlantı aktarımı
  sniproxy.py    443/80 saydam SNI yönlendiricisi
  hostsfile.py   hosts dosyası yönetimi
  probe.py       teşhis ve otomatik yöntem seçimi
  launcher.py    Discord/tarayıcı başlatma, PAC üretimi
  gui.py         grafik arayüz
  __main__.py    komut satırı arayüzü
discordpass_app.py   exe giriş noktası
```

</details>

---

## Yasal not

Discord'a erişim Türkiye'de mahkeme kararıyla engellenmiştir. Bu araç kendi
hesabına erişmen için yazılmıştır; engelin hukuki durumu ve kişisel sorumluluk
kullanıcıya aittir.
