<div align="center">

# cloudinit

**Iš tuščios mašinos padaro Debian 13 host'ą su vardu, pasiekiamą per SSH, be klaviatūros.**

[![Tests](https://github.com/lk-risb/cloudinit/actions/workflows/tests.yml/badge.svg)](.github/workflows/tests.yml)
[![Debian](https://img.shields.io/badge/Debian-13_trixie-A81D33?logo=debian&logoColor=white)](https://www.debian.org/)
[![Secrets](https://img.shields.io/badge/secrets-gitleaks-blue)](SECURITY.md)
[![License](https://img.shields.io/badge/License-EUPL--1.2-blue)](LICENSE)

</div>

Mašina gauna naudotoją `debian` su jūsų SSH raktu, prisijungimą per SSH tik su raktu ir automatinius saugumo atnaujinimus. Pirmą kartą startuodama ji gali
prisijungti ir prie NetBird tinklo. In English: [README.md](README.md).

**DĖMESIO: INSTALL ištrina visą diską.** Ir USB atmintinė, ir network boot'as pradeda diegimą po 10 sekundžių ir nieko neklausia. Kol network boot'as
įjungtas, ištrinamas kiekvienas kompiuteris, kuris startuoja iš to tinklo, išskyrus jau baigtas mašinas.

| Būdas | Kam skirtas | Įrankiai kataloge `provision/` |
|---|---|---|
| USB atmintinė | vienai mašinai arba daugeliui iš eilės | `make-installer.sh`, `write-usb.sh` |
| Network boot | daugeliui mašinų viename laidiniame tinkle | `make-pxe.sh --batch`, `pxe-server.sh` |
| Cloud seed | virtualiai mašinai iš Debian cloud image'o | `make-seed.sh` |

USB atmintinei ir network boot'ui reikia laido su DHCP ir internetu (atmintinė turi ir `--offline`). Wi-Fi nepalaikomas.

Su `--generic` viena atmintinė, vienas katalogas ar seed'as tinka daugeliui mašinų. Vardas sudaromas iš laidinės tinklo plokštės MAC adreso paskutinių
6 šešioliktainių skaitmenų. Installer'is ima vienintelį vidinį diską. Jei disko nėra arba jų keli, jis nieko neištrina.

## Greita pradžia

Mašinai, kurioje ruošiate failus, reikia `python3`, `xorriso`, `cpio`, `gzip`, `curl` ir `gpg`.

```bash
git clone https://github.com/lk-risb/cloudinit.git
cd cloudinit
```

### USB atmintinė

Atsisiųskite Debian 13 netinst ISO ir patikrinkite jį pagal Debian pasirašytą `SHA256SUMS`.

```bash
provision/make-installer.sh --iso debian-13.x.y-amd64-netinst.iso --generic --ssh-key ~/.ssh/id_ed25519.pub --out installer.iso
sudo provision/write-usb.sh --iso installer.iso
```

Startuokite mašiną iš atmintinės. Baigusi ji išsijungia. Ištraukite atmintinę, tada mašiną įjunkite.

### Network boot

Atsisiųskite ir patikrinkite Debian `netboot.tar.gz` ([kaip](docs/paruosimas.md#pasiruošimas)). `SERVER` yra Debian 13 mašina tame pačiame laidiniame
tinkle su paketu `dnsmasq-base`.

```bash
provision/make-pxe.sh --batch --netboot netboot.tar.gz --out pxe --ssh-key ~/.ssh/id_ed25519.pub
scp -r pxe debian@SERVER:
```

Serveryje:

```bash
sudo pxe/pxe-server.sh start
sudo pxe/pxe-server.sh status
sudo pxe/pxe-server.sh stop
```

Kiekvienos mašinos boot meniu pasirinkite network boot'ą. Daugiau nieko spausti nereikia. Prieš `start` perskaitykite, kaip
[apsaugoti mašinas, kurios tame tinkle jau yra](docs/paruosimas.md#pasiruošimas).

### Cloud seed

```bash
provision/make-seed.sh --hostname host-01 --ssh-key ~/.ssh/id_ed25519.pub --out seed.iso
```

Prijunkite `seed.iso`, kai Debian 13 genericcloud image'as startuoja pirmą kartą.

## Daugiau

- [docs/paruosimas.md](docs/paruosimas.md): visos parinktys, prisijungimas prie tinklo, kas išbandyta ir kas ne
- [CONTRIBUTING.md](CONTRIBUTING.md): patikros ir release'ai (angliškai)
- [SECURITY.md](SECURITY.md): kas čia yra paslaptis, kaip pranešti apie problemą (angliškai)

## Licencija

EUPL-1.2. Žr. [LICENSE](LICENSE) ir [NOTICE](NOTICE).
