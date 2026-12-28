# Debian 13 mašinos paruošimas

Rinkinys įdiegia Debian 13 ir padaro mašiną pasiekiamą: naudotojas `debian` su jūsų SSH raktu ir `sudo` be slaptažodžio, SSH tik su raktu, užrakintas
root'as, automatiniai saugumo atnaujinimai (be automatinio perkrovimo) ir, jei norite, prisijungimas prie tinklo (join'as) per pirmą startą. Daugiau
nieko jis neįdiegia. In English: [provisioning.md](provisioning.md).

## Pasirinkite būdą

| Būdas | Kam skirtas | Įrankis |
|---|---|---|
| Installer ISO | fizinei mašinai arba naujai VM | `provision/make-installer.sh`, tada `provision/write-usb.sh` |
| Network boot | daugeliui mašinų viename laidiniame tinkle | `provision/make-pxe.sh --batch`, tada `pxe-server.sh` |
| Cloud-init seed | Debian 13 genericcloud image'ui | `provision/make-seed.sh` |

Reikia jūsų SSH viešojo rakto (`.pub` failo). Ruošimo įrankiams reikia `python3` ir `xorriso`. Installer ISO dar reikia `cpio`, `gzip`, o
NetBird paketui – `curl` ir `gpg`.

## Bendros parinktys

| Parinktis | Reikšmė |
|---|---|
| `--hostname NAME` | mašinos vardas (raidės, skaitmenys, brūkšneliai) |
| `--generic` | viena atmintinė ar seed'as daugeliui mašinų, žr. toliau |
| `--netbird-key-file FILE` | tik seed'ui: NetBird setup raktas (vienas UUID); reikia `--netbird-url` arba `EFDI_NETBIRD_URL` |
| `--timezone Area/City` | pagal nutylėjimą UTC arba `EFDI_TIMEZONE` |
| `--console-password-hash-file FILE` | `debian` slaptažodis tik klaviatūrai ir ekranui; hash'ą padaro `mkpasswd -m yescrypt` |
| `--label TEXT` | pavadinimas boot meniu, motd, naudotojo varde ir klaidos ekrane; pagal nutylėjimą `Debian` arba `EFDI_LABEL` |
| `--suffix -name` | vardo galas su `--generic`; pagal nutylėjimą `-host` arba `EFDI_HOST_SUFFIX` |

## Installer ISO

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-netinst.iso --disk /dev/sda --hostname host-01 \
    --ssh-key ~/.ssh/id_ed25519.pub --out installer.iso
sudo provision/write-usb.sh --iso installer.iso
```

Pirmiausia patikrinkite netinst ISO pagal Debian pasirašytą `SHA256SUMS`.

**Dėmesio: installer'is ištrina `--disk` nieko neklausęs.** Patikrinkite, ar toje mašinoje disko pavadinimas tikrai toks. `write-usb.sh` irgi ištrina visą
atmintinę. Jis priima tik USB diską, kuriame nėra veikiančios sistemos, paprašo įvesti `WIPE <device>` ir įrašytą atmintinę perskaito dar kartą.

1. Prijunkite tinklo laidą su DHCP ir internetu. Wi-Fi nepalaikomas.
2. Startuokite mašiną iš atmintinės. Diegimas prasideda po 10 sekundžių ir nieko neklausia.
3. Baigusi mašina išsijungia. Ištraukite atmintinę, tada mašiną įjunkite. Su `--reboot-when-done` ji persikrauna; tai naudokite tik tada, kai mašina negali
   vėl startuoti iš atmintinės.

Jei diegimas nebaigtas per 40 minučių, ekrane parodoma `INSTALL FAILED` ir mašina išsijungia.

| Parinktis | Kada naudoti |
|---|---|
| `--ip a.b.c.d/nn --gateway IP [--dns IP]` | adresas statinis |
| `--interface enp3s0` | installer'is turi naudoti konkrečią tinklo plokštę |
| `--mirror host[:port] [--mirror-dir /debian]` | turite savo Debian mirror'ą |
| `--proxy http://host:port` | internetas pasiekiamas tik per proxy (be naudotojo vardo ir slaptažodžio) |
| `--resolvers IP[,IP]` | DHCP duotas DNS neveikia; naudojama tik tada ir lieka mašinoje |
| `--join NAME`, `--join-code-file FILE` | join'as per pirmą startą, žr. toliau |
| `--netbird-version V`, `--netbird-package-dir DIR`, `--no-netbird-package` | NetBird paketas atmintinėje |

Pagal nutylėjimą NetBird paketą atsisiunčia mašina, kurioje ruošiate ISO, ir įdeda jį į ISO. Ji priima tik iš anksto nurodytą repozitorijos raktą
(kitą galima nurodyti per `EFDI_NETBIRD_KEY_FPR`) ir patikrina parašą bei kontrolines sumas.

### Diegimas be tinklo

`--offline` reikia Debian DVD-1 ISO (8 GB ar didesnės atmintinės). Diegiant tinklas nenaudojamas. `unattended-upgrades` mašina įdiegia per pirmą startą,
kai pasiekia `deb.debian.org`. Join'as irgi laukia tinklo.

## Viena atmintinė ar seed'as daugeliui mašinų (`--generic`)

- Mašinos vardas yra pirmos laidinės tinklo plokštės (niekada ne Wi-Fi) MAC adreso paskutiniai 6 šešioliktainiai skaitmenys ir suffix'as.
- Installer'is ištrina vienintelį vidinį diską (ne USB ir ne išimamą). Jei vidinio disko nėra arba jų keli, jis nieko neištrina, parodo priežastį ir po 60
  sekundžių mašiną išjungia.
- `--pick smallest|largest|first` parenka vieną iš kelių vidinių diskų. Tą patį startuojant daro `efdi_pick=smallest` kernel'io eilutėje.
- ISO su join kodu yra paslaptis. Kodą gali panaudoti kiekvienas, kas turi atmintinę.

## Network boot

Skirtas naujų mašinų partijai viename laidiniame tinkle. Diegimą teikia viena to tinklo mašina (Debian 13, laidinė tinklo plokštė, adresas iš DHCP).
Žmogus kiekvienoje naujoje mašinoje tik pasirenka network boot'ą. Daugiau nieko spausti nereikia: mašina įsidiegia, persikrauna ir atlieka join'ą.

**Dėmesio: kol network boot'as įjungtas, kiekvienas kompiuteris, kuris startuoja iš to tinklo, po 10 sekundžių ištrinamas be klausimo.** Tas 10 sekundžių
apie tai rašoma ekrane. Norėdami sustabdyti, paspauskite rodyklę žemyn ir Enter (UEFI) arba Enter (BIOS). Tada kompiuteris startuoja iš savo disko.

Ta pati mašina pati antrą kartą neįdiegiama:

- Diegimo pabaigoje mašina praneša serveriui. Serveris tai saugo kataloge `pxe/machines/`, taip pat ir po serverio perkrovimo.
- Nuo tada tos mašinos meniu po 10 sekundžių paleidžia jos diską. Žmogus vis tiek gali pasirinkti INSTALL ir įdiegti iš naujo.
- Pusiaukelėje nutrūkęs diegimas nieko nepranešė. Kitas network boot'as mašiną įdiegia iš naujo.
- Jei pabaigoje mašina nepasiekia serverio, ji ne persikrauna, o išsijungia, ir `status` prie jos rodo `no`. Jos diegimas baigtas. Prieš ją įjungdami,
  serveryje paleiskite `touch pxe/machines/aa-bb-cc-dd-ee-ff.finished` su jos MAC adresu. Be to BIOS mašina, kol network boot'as įjungtas, bus įdiegta
  iš naujo.

Vardas, disko pasirinkimas, SSH raktas ir join'as yra tokie patys kaip atmintinėje su `--generic`. Veikia ir UEFI (su Secure Boot), ir BIOS.

Jei mašinos boot tvarkoje tinklas yra pirmas, keisti nieko nereikia. Po diegimo ji 10 sekundžių rodo meniu ir startuoja iš savo disko. Kai network boot'as
išjungtas, firmware'as trumpai palaukia tinklo ir tada startuoja iš disko.

### Pasiruošimas

1. Savo kompiuteryje atsisiųskite Debian network boot failus.

   ```bash
   curl -fsSLO https://deb.debian.org/debian/dists/trixie/main/installer-amd64/current/images/netboot/netboot.tar.gz
   ```

2. Atsisiųskite jų kontrolines sumas.

   ```bash
   curl -fsSLO https://deb.debian.org/debian/dists/trixie/main/installer-amd64/current/images/SHA256SUMS
   ```

3. Palyginkite. Atsakymas turi būti `netboot.tar.gz: OK`. Po naujo Debian point release'o atsisiųskite iš naujo: seni failai sustoja su klaida „no kernel
   modules“.

   ```bash
   sed -n 's# ./netboot/netboot.tar.gz# netboot.tar.gz#p' SHA256SUMS | sha256sum -c
   ```

4. Padarykite katalogą. `--out` katalogo dar neturi būti. `--batch` visada reiškia ir `--generic`. Čia tinka ir kitos installer ISO parinktys, išskyrus
   `--ip`, `--offline` ir NetBird paketo parinktis.

   ```bash
   provision/make-pxe.sh --batch --netboot netboot.tar.gz --out pxe --ssh-key ~/.ssh/id_ed25519.pub --suffix -edge \
       --join join.example --join-code-file code.txt
   ```

5. Nukopijuokite katalogą į mašiną, kuri teiks diegimą.

   ```bash
   scp -r pxe debian@SERVER:
   ```

6. Serveryje įdiekite DHCP ir TFTP programą. Imkite `dnsmasq-base`: paketas `dnsmasq` dar ir per kiekvieną startą paleidžia DNS serverį.

   ```bash
   sudo apt-get install dnsmasq-base
   ```

7. Apsaugokite kiekvieną mašiną, kuri šiame tinkle jau yra ir turi išlaikyti savo diską, jei jos boot tvarkoje tinklas yra pirmas. MAC adresą rašykite
   mažosiomis raidėmis su brūkšneliais. UEFI mašina, įdiegta su ankstesne partija, turi žymę diske, jai nieko nereikia.

   ```bash
   touch pxe/machines/aa-bb-cc-dd-ee-ff.finished
   ```

### Mašinų diegimas

1. Serveryje įjunkite network boot'ą. Imama laidinė tinklo plokštė, per kurią eina default route'as. Kitos plokštės pavadinimą prirašykite gale.

   ```bash
   sudo pxe/pxe-server.sh start
   ```

2. Kiekvieną mašiną laidu prijunkite prie to paties tinklo ir prie elektros. Pirmiausia įdiekite vieną mašiną, tada kitas.
3. Įjunkite mašiną ir atidarykite boot meniu (dažnai F12, F9 arba Esc). Pasirinkite tinklo plokštę, IPv4. Daugiau nieko nespauskite. **Tai ištrina
   diską.**
4. Pažiūrėkite mašinas: vardas, pradžia, pabaiga. `no` reiškia, kad diegimas nebaigtas.

   ```bash
   sudo pxe/pxe-server.sh status
   ```

5. Kai visos mašinos baigtos, išjunkite network boot'ą. Po 12 valandų jis išsijungia ir pats.

   ```bash
   sudo pxe/pxe-server.sh stop
   ```

6. Serveryje ištrinkite installer'io atsakymus: juose yra join kodas. Kitą katalogo dalį palikite, joje įrašytos baigtos mašinos. Kitai partijai naują
   katalogą nukopijuokite ant šio (skyriaus „Pasiruošimas“ 5 žingsnis).

   ```bash
   rm pxe/preseed.cfg
   ```

7. Savo kompiuteryje ištrinkite katalogą.

   ```bash
   rm -r pxe
   ```

8. Prisijunkite per serverį. Kol join'as neatliktas, mašina ekrane rodo savo vardą ir adresą.

   ```bash
   ssh -J debian@SERVER debian@ADDRESS
   ```

Jei nešiojamasis kompiuteris nesiūlo network boot'o, jo firmware'e įjunkite „network stack“ arba „PXE boot“. Jei Secure Boot atmeta failą, ten pat leiskite
„Microsoft 3rd party UEFI CA“. To reikia ir atmintinei. Jei viena iš kelių mašinų rodo tinklo klaidą, įjunkite ją iš naujo. DHCP serveris gali pasiūlyti tą
patį adresą dviem mašinoms, kurios paklausia tą pačią sekundę.

Serveris mašiną atpažįsta iš tinklo plokštės, per kurią ji startuoja, MAC adreso:

- Nenaudokite vieno USB tinklo adapterio ar dock'o keliems nešiojamiesiems kompiuteriams. Antrasis tada laikomas baigtu ir startuoja iš savo disko.
- Baigta mašina be UEFI, kuri startuoja per kitą tinklo plokštę, laikoma nauja ir ištrinama.
- Mašinos su keliomis laidinėmis plokštėmis vardas `status` lentelėje gali skirtis nuo tikrojo.
- Jei baigtoje mašinoje INSTALL pasirinkote ranka ir diegimas nepavyko, vėl pasirinkite INSTALL ranka.
- „Failed to retrieve the preconfiguration file“ baigtoje mašinoje: jos meniu jos nepasiekė, ir serveris diegimą atmetė. Niekas neištrinta. Perkraukite
  mašiną.

### Ką serveris daro ir ko nedaro

- Adresų jis nedalija. Tai visiems daro paties tinklo DHCP serveris. Mūsų serveris tik prideda „startuok iš čia“ (proxy-DHCP) mašinoms, kurios prašo network
  boot'o.
- Jis atsako tik per tą vieną laidinę plokštę: UDP 67, 69 ir 4011, TCP 8069. EFDI edge'e jis tai plokštei atidaro šiuos port'us edge'o firewall'e ir per
  `stop` juos vėl uždaro.
- Iki `start` jis išjungtas. Jis vėl išjungtas po `stop`, po 12 valandų arba po serverio perkrovimo. Startuojant serveriui niekas neįsijungia.
- Iš tinklo jis priima vieną dalyką: pranešimą „šis MAC adresas baigtas“, ne daugiau kaip iš 200 mašinų. Pranešimas gali tik išsaugoti diską, niekada jo
  neištrina. Kas nors tame tinkle gali nusiųsti netikrą pranešimą. Tada mašina ne diegiama, o startuoja iš savo disko.
- **Kol jis veikia, installer'io atsakymus gali perskaityti kiekvienas tame tinkle (paprastas HTTP):** join kodą, SSH viešąjį raktą ir, jei davėte, konsolės
  slaptažodžio hash'ą. Kodas atveda tik į laukiančiųjų grupę (`WAITING`), kuri nieko nepasiekia: kiekvieną mašiną toliau įleidžia žmogus. Šiai partijai
  naudokite atskirą kodą, tegul jis greitai baigiasi, ir po paskutinės mašinos network boot'ą išjunkite.

### Kas atsiunčiama iš interneto

| Iš kur | Kas | Vienai mašinai |
|---|---|---|
| serveris | boot loader'is, kernel'is, installer'is, atsakymai | apie 60 MB |
| `deb.debian.org`, `security.debian.org` | visi paketai (naujausi, todėl antro atnaujinimo nereikia) | apie 470 MB |
| join vardas, `pkgs.netbird.io` | join script'as ir NetBird per pirmą startą | žr. join script'ą |

Virtualioje mašinoje vienas diegimas truko 9 minutes. Dešimčiai mašinų vienu metu reikia apie 5 GB. Jei diegimas nebaigtas per 40 minučių, mašina išsijungia,
o jos senas diskas jau ištrintas. Todėl dešimt mašinų vienu metu įjunkite tik tada, kai linija yra 50 Mbit/s ar greitesnė. Lėtesnėje linijoje įjunkite jas
grupėmis.

Paketai vietoje neteikiami: mirror'as ar cache'as serveryje būtų dar viena paslauga, o jo adresas liktų kiekvienos įdiegtos mašinos paketų nustatymuose.

Debian network boot failuose nėra firmware'o lustams (Wi-Fi, grafikai), o ISO jis yra. Pirmoje mašinoje pažiūrėkite, ko trūksta:

```bash
sudo dmesg | grep -i firmware
```

### Viena mašina pagal MAC adresą

```bash
provision/make-pxe.sh --netboot netboot.tar.gz --tftp-root /srv/tftp --http-root /srv/http --server http://192.0.2.5:8080 \
    --mac aa:bb:cc:dd:ee:ff --disk /dev/sda --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub
provision/make-pxe.sh --remove --tftp-root /srv/tftp --http-root /srv/http --mac aa:bb:cc:dd:ee:ff
```

Script'as parašo failus vienam MAC adresui. DHCP, TFTP ir HTTP serverius paleidžiate jūs. BIOS mašina startuoja iš `pxelinux.0`, UEFI mašina iš
`debian-installer/amd64/bootnetx64.efi`. Adresas gaunamas iš DHCP, todėl `--ip` atmetamas.

**Dėmesio: mašina, kuriai yra įrašas, ištrinama be klausimo.** Po diegimo paleiskite `--remove`. Preseed'e yra join kodas, ir jis keliauja paprastu HTTP:
naudokite atskirą tinklą bei vienkartinį kodą ir išjunkite katalogų sąrašą.

## Cloud-init seed

```bash
provision/make-seed.sh --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub --out seed.iso
```

Prijunkite `seed.iso`, kai Debian 13 genericcloud image'as startuoja pirmą kartą. Statiniam adresui reikia `--ip`, `--gateway` ir `--interface`.

## Join'as per pirmą startą (installer ISO ir network boot)

Image'e nėra NetBird setup rakto. `--join NAME` įdiegia `efdi-join.service`. Mašina atsisiunčia `https://NAME/join/linux`, paleidžia jį tik atsisiuntusi visą
ir bando tol, kol pavyksta, taip pat ir po perkrovimo: kas 30 sekundžių, kol nepavyksta atsisiųsti, ir kas 5 minutes, kai nepavyksta pats join
script'as (serveris skaičiuoja neteisingus kodus). Nesėkmė nieko nestabdo. Faile `/etc/efdi/join` (root, 0600) yra `NAME=` ir `CODE=`. Po join'o kodas
ištrinamas.

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-DVD-1.iso --offline --generic --suffix -edge --ssh-key ~/.ssh/id_ed25519.pub \
    --join join.example --join-code-file code.txt --no-netbird-package --out installer.iso
```

Be `--join-code-file` konsolėje rodomas mašinos vardas, adresas ir eilutė `sudo efdi-join`. Įveskite ją per SSH kaip `debian`: ji paklausia kodo ir jo
nerodo. Klaviatūra ją įvesti galima tik tada, kai image'as padarytas su `--console-password-hash-file`.

```bash
sudo journalctl -u efdi-join
```

## NetBird join'as (cloud-init seed)

Join'as veikia kaip `efdi-join-mesh.service`. Jis bando kas 30 sekundžių ir paskutinę klaidą rodo konsolėje. Po 20 bandymų jis parašo `NETBIRD JOIN FAILED`
ir mašiną išjungia. Raktas lieka diske (mode 600), ir per kitą startą bandoma vėl. Po join'o raktas ištrinamas.

```bash
sudo systemctl status efdi-join-mesh
sudo journalctl -u efdi-join-mesh
```

Ruošimo įrankiai įspėja, kai management URL neatsako per TLS. Rakto jie patikrinti negali: prieš siųsdami kitas, paleiskite vieną mašiną.

## Paslaptys

ISO, seed'as ar preseed'as su setup raktu, join kodu arba slaptažodžio hash'u yra paslaptis. Panaudoję ištrinkite. Kur galima, naudokite vienkartinius kodus.

## Testai

`tools/release-test.sh` paleidžia ShellCheck ir unit testus. Sistemos komandos juose pakeistos netikromis. Generic installer ISO be tinklo išbandytas
virtualiose mašinose: BIOS ir UEFI su Secure Boot, image'as kaip USB atmintinė, vėlai atsirandanti atmintinė, diegimas ant seno, du vidiniai diskai, prijungta
tik antra tinklo plokštė, join adresas, kuris iš pradžių atsako 404, o vėliau duoda script'ą, ir join script'as iki rakto klausimo.

Network boot'as (`--batch`) išbandytas virtualiose mašinose, tinkle su savo DHCP serveriu, su BIOS ir su UEFI Secure Boot, kai boot tvarkoje tinklas
pirmas: nuo įjungimo iki join eilutės (netikra join paslauga) nepaspaudus nė vieno klavišo, du diegimai vienu metu, kitas baigtos mašinos network boot'as (savo
diskas, taip pat po serverio perkrovimo ir dingus meniu failui), pusiaukelėje nutrauktas diegimas (įdiegta iš naujo), mašina, kuri negali pranešti
(išsijungia), įprastas klientas, DHCP serveris su neveikiančiu DNS (`--resolvers`), išsijungimas pačiam (su trumpesniu laiku). Įrašas vienam MAC adresui
išbandytas su UEFI iki installer'io pradžios.

Neišbandyta: network boot'as su tikra įranga, dešimt mašinų vienu metu, Windows diskas už meniu, join'as su tikru kodu, 40 minučių ribos pranešimas, seed'as ir
`--interface`.
