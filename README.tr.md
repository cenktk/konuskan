# Konuşkan

[English](README.md) · **Türkçe**

Sesle çalışan masaüstü iş arkadaşı. Siz konuşursunuz, o sesli yanıt verir; işi sizin kendi Claude Code'unuz yapar.
Konuşmayı yazıya çevirme, ses algılama, seslendirme ve hafıza bilgisayarınızda çalışır.

Bu sayfa kısa Türkçe özettir. Ayar tablosu, klasör yapısı ve test kapsamı gibi ayrıntılar [İngilizce README](README.md) içindedir.

## Ekran görüntüleri

Görüntüler geniş bir tarayıcı penceresinde, örnek verilerle alındı.

| Karakter ana sayfası | Toplantı: iş adımları, notlar, dosya önizleme |
|---|---|
| ![Karakter ana sayfası: her karakter için son toplantı, görevler ve geçmiş işler](docs/img/home.png) | ![Yüz ve altyazı, iş adımları paneli, notlar ve Markdown dosya önizlemesi](docs/img/stage.png) |

![Bir Bash komutu çalışmadan önce izin isteyen onay kartı; İzin ver ve Reddet düğmeleri](docs/img/approval.png)

## Neler gerekir

- macOS, Apple Silicon. Başka sistemlerde denenmedi.
- Kurulu ve giriş yapılmış Claude Code.
- Mikrofon.
- İlk kurulumda yaklaşık 1,3 GB, ilk açılışta yaklaşık 460 MB indirme.

## Kurulum

Adımları siz ya da bir kodlama ajanı (Claude Code, Codex) uygulayabilir. **Siz** yazan adımları bilgisayarın başındaki kişi yapar.

1. Makineyi kontrol edin. `uname -sm` komutu `Darwin arm64` yazmalı. Yazmıyorsa durun.
2. `uv --version` hata verirse `uv` kurun:

   ```bash
   brew install uv
   ```

3. `claude --version` hata verirse Claude Code kurun:

   ```bash
   curl -fsSL https://claude.ai/install.sh | bash
   ```

4. **Siz:** Claude Code'a giriş yapın. Terminalde `claude` çalıştırıp oturum açın. Ardından `claude auth status` komutu `"loggedIn": true` yazmalı. Bir ajan bu adımda durup size sormalıdır; sizin yerinize giriş yapamaz.

   Kullanım şartları notu: Konuşkan yalnızca sizin Claude Code komut satırı aracınızı başlatır ve giriş bilgilerinizi görmez. Yine de Anthropic'in abonelik girişinin üçüncü taraf araçlarla kullanılmasına dair kuralları net değildir (`docs/TERMS.md`; hukuki tavsiye değildir). Belgelenmiş yol API anahtarıdır: ortamda `ANTHROPIC_API_KEY` tanımlıysa Claude Code onu kullanır. Hangisini kullanacağınız sizin kararınızdır.

5. Kodu alın ve motoru kurun. İlk kurulum yaklaşık 1,3 GB indirir (Python, torch, Whisper ve seslendirme kitaplıkları):

   ```bash
   git clone https://github.com/cenktk/konuskan.git && cd konuskan/engine && uv sync
   ```

6. Claude kotanızı harcamadan kurulumu sınayın. Önce macOS'un Türkçe sesi olan Yelda'nın kurulu olduğunu kontrol edin; şu komut bir satır yazmalı:

   ```bash
   say -v '?' | grep Yelda
   ```

   Yazmıyorsa Yelda'yı Sistem Ayarları > Erişilebilirlik > Sesli İçerik bölümünden ekleyin. Sonra testi çalıştırın. Test 0 koduyla bitmeli ve hiç `FAIL` satırı yazmamalı:

   ```bash
   KONUSKAN_HOME="$(mktemp -d)" uv run python tests/selftest.py --fast
   ```

   Bu test, kendi geçici klasörüne Whisper `small` modelini (yaklaşık 460 MB) indirir.

7. `engine/` klasöründen başlatın. Sayfa tarayıcıda açılır:

   ```bash
   uv run konuskan-engine --open
   ```

8. **Siz:** macOS sorduğunda mikrofon iznini verin. **Ekran paylaş** seçeneğini ilk açtığınızda ekran kaydı iznini verin. İlk açılışta Whisper `small` modeli ve ses indirilir; hazır olana kadar durum etiketi "Hazırlanıyor" yazar.
9. **Siz:** önce **"hey konuşkan"** deyin, sonra cümlenizi söyleyin.

Tarayıcı yerine masaüstü penceresi isterseniz Rust kurun ve `shell/` klasöründe `cargo run` çalıştırın. Ayrıntılar İngilizce README'nin "Run" bölümündedir.

## Uyandırma sözcüğü

Eller serbest kipte uygulama yalnızca **"hey konuşkan"** ya da **"hey" + etkin karakterin adı** ("hey Ayşe") ile başlayan cümleleri dinler. Bu söz olmadan söylenenleri yok sayar.

- Sözü tek başına söylerseniz uygulama 10 saniye bekler: "Dinliyorum, komutu söyleyin." yazar ve sonraki cümleyi komut olarak alır.
- Söze benzeyen bir şey duyarsa ne duyduğunu bir bildirimle gösterir.
- Kapatmak için: Ayarlar (⚙) > **Uyandırma sözcüğü ... şart** kutusunun işaretini kaldırın. O zaman duyduğu her cümleyi komut olarak işler.
- **Bas-konuş** (**Space** tuşunu basılı tutun), yazarak gönderilen metin ve açık bir onay kartına verilen sesli evet/hayır yanıtı bu sözü gerektirmez.
- Hoparlörde, uygulama konuşurken mikrofon dinlenmez. **Kulaklık kipi** mikrofonu açık tutar; o zaman konuşmaya başlamanız yanıtı keser.

## Kullanım

1. **Karakter seçin.** Uygulama karakter ana sayfasında açılır. **Devam et** karakteri açar, **Düzenle** değiştirir, **Yeni karakter** yenisini ekler (ad, nasıl konuşacağı, ses, çalışma klasörü).
2. **Konuşun.** "hey konuşkan" deyip cümlenizi söyleyin ya da alt çubuğa yazıp Enter'a basın. **Sustur** mikrofonu kapatır, **Sözünü kes** (Esc) yanıtı keser, ayarlardaki **Bas-konuş** yalnız tuşla konuşmaya geçirir.
3. **İşi izleyin.** **Çalışma** paneli Claude Code'un çalıştırdığı her aracı özetiyle ve süresiyle listeler. Dosya yazma, komut çalıştırma, internetten sayfa çekme ve çalışma klasörü dışındaki okumalar önce bir onay kartı gösterir. Karta tıklayın ya da kısa bir "evet, onaylıyorum" veya "hayır" ile sesli yanıt verin.
4. **Notlar.** Bir karar, yapılacak iş ya da hatırlanacak bir şey söylediğinizde **Karar / Yapılacak / Hafızaya** paneline yazılır.
5. **Toplantılar.** Konuşmanın ilk cümlesi toplantı başlığı olur. **Bitir** toplantıyı kaydeder; sonraki konuşma yeni bir Claude oturumuyla başlar.
6. **Arka plan görevleri.** **Görev olarak ver** metni arka planda çalışan bir göreve dönüştürür. Sonuç **Görevler** bölümüne düşer ve asistan bittiğini söyler.
7. **Ekran.** **Ekran paylaş** açıkken, sorduğunuzda Claude ana ekranın tek bir karesine bakar. Kare diske yazılmaz.
8. **Kullanım.** Alt çubuktaki halka biçimli gösterge 5 saatlik kullanım penceresini gösterir. Tıklayınca bugünün ve son 7 günün token sayıları açılır.

Onay kartlarına sesli yanıt: "evet", "onaylıyorum", "onayla" ya da "izin veriyorum" izin verir. "hayır", "reddet", "iptal", "vazgeç", "dur", "yapma" ya da "verme" reddeder. "tamam", "olur", "devam" gibi belirsiz sözler hiçbirini yapmaz; kart beklemeye devam eder. Arka plan görevlerinin kartları yalnız tıklamayla yanıtlanır.

## Ses

Varsayılan ses, bir referans sesle çalışan Türkçe Pocket TTS'tir. Hazır sesler `anna`, `eve`, `fantine` ve `charles`'tır; her karakterin kendi sesi olabilir.

Kendi referans kaydınızı kullanmak için dosyayı veri klasöründe `voice/ref.wav` olarak kaydedin (16-bit PCM WAV) ve motoru yeniden başlatın. Yalnızca kullanım hakkına sahip olduğunuz bir sesi kullanın.

Pocket TTS çalışmazsa cümle macOS'un Yelda sesiyle okunur. Hiçbir ses çalışmazsa uygulama yalnız yazı gösterir.

Rakamlar, tarihler, saatler ve para tutarları okunmadan önce Türkçe sözcüklere çevrilir. Bilinen İngilizce sözcükler ses için Türkçe harflerle yazılır ("meeting" sözcüğü "miting" diye okunur). Ekrandaki metin değişmez.

## Sorun giderme

- **Konuşunca yanıt vermiyor.** Cümleye "hey konuşkan" ile başlayın. **Sustur**'un açık olmadığını ve dinlemenin **Bas-konuş**'a ayarlı olmadığını kontrol edin. "Duydum: ..." bildirimi ne duyduğunu gösterir.
- **"Hazırlanıyor" uzun süre kalıyor.** İlk açılışta model ve ses indirilir. Bekleyin; sonraki açılışlar indirme yapmaz.
- **"Mikrofon sessiz geliyor" bildirimi.** macOS mikrofonu engelliyor. Sistem Ayarları > Gizlilik ve Güvenlik > Mikrofon bölümünden motoru başlatan uygulamaya (terminaliniz ya da Konuskan.app) izin verin.
- **Claude hata veriyor ya da yazılan metne yanıt gelmiyor.** `claude auth status` çalıştırın; `"loggedIn": true` yazmalı. Yazmıyorsa `claude` çalıştırıp giriş yapın.
- **Konuşurken sizi duymuyor.** Hoparlörde, uygulama konuşurken mikrofon kapalıdır. Önce **Esc**'ye basın ya da kulaklık takıp **Kulaklık kipi**'ni açın.
- **Ses düz macOS sesi.** Pocket TTS yüklenemedi ve motor `say` sesine geçti; uygulama bunu bir bildirimle söyler. Model ilk kullanımda indirilir ve ağ gerektirir. Yeniden denemek için motoru yeniden başlatın.
- **Onay kartı kayboluyor.** Konuşmadan gelen kart 60 saniye sonra reddedilir (`permission_timeout_s`).
- **Test `FAIL` yazıyor.** Her seferinde yeni bir `KONUSKAN_HOME` klasörü kullanın ve Yelda sesinin kurulu olduğunu kontrol edin.

## Verileriniz ve güvenlik

- Verileriniz `~/Library/Application Support/Konuskan/` klasöründe durur (`KONUSKAN_HOME` ile değiştirilebilir): ayarlar, karakterler, hafıza, toplantılar, ses ve modeller.
- Claude Code hiçbir zaman izin atlama kipinde çalışmaz. Çalışma klasörü içindeki okumalar serbesttir. Klasör dışındaki okumalar, yazmalar, komutlar ve internetten sayfa çekme onay kartı gösterir.
- Web araması (`WebSearch`) kart göstermeden çalışır; yani bir arama sorgusu size sorulmadan bilgisayarınızdan çıkabilir.
- `~/.claude` ayarlarınız, CLAUDE.md dosyanız ve MCP sunucularınız, ilgili ayarı işaretlemediğiniz sürece yüklenmez. İstisna: `config.json` içindeki `mcp_servers` altına kendiniz eklediğiniz sunucu yüklenir; araçlarının her çağrısı onay kartı gösterir, `credentials` ve `payment_cards` adlı araçlar ise Claude'dan gizlenir ve reddedilir.
- Claude'a söyledikleriniz ve (**Ekran paylaş** açıkken) ekran karesi, her Claude Code konuşması gibi Claude hesabınıza gider. Konuşmayı yazıya çevirme ve seslendirme Mac'inizde çalışır.

## Lisans

MIT, bkz. `LICENSE`. Üçüncü taraf kodu, modeller ve seslerin lisansları [İngilizce README](README.md#license) içinde sayılmıştır. Modeller ve sesler bu deponun parçası değildir; ilk kullanımda indirilir ve kendi lisanslarını korur.
