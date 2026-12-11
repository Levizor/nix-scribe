# Changelog

## [0.2.0](https://github.com/Levizor/nix-scribe/compare/v0.1.0...v0.2.0) (2026-12-11)


### Features

* **console:** add console module contract and scanner ([#204](https://github.com/Levizor/nix-scribe/issues/204)) ([ea4b955](https://github.com/Levizor/nix-scribe/commit/ea4b9550e30278bf50e24787c5612058f2762998))
* **environment:** add environment.variables module contract and scanner ([#206](https://github.com/Levizor/nix-scribe/issues/206)) ([1bc036b](https://github.com/Levizor/nix-scribe/commit/1bc036bc2029b8c67c1f16a37b3d0a7e427bdb2b))
* **export:** add FlakeExporter backend and LambdaNode AST support ([#192](https://github.com/Levizor/nix-scribe/issues/192)) ([3305d3f](https://github.com/Levizor/nix-scribe/commit/3305d3fd51b0e77807d97f703418ca955f1a2ec0))
* **export:** add FlakePartsExporter and custom exporter library support ([#193](https://github.com/Levizor/nix-scribe/issues/193)) ([0fb831c](https://github.com/Levizor/nix-scribe/commit/0fb831c9319048f1c0ed10eff220e4d13a5fedab))
* **export:** add Nix AST, NixAttrFolder, and pure NixRenderer ([#190](https://github.com/Levizor/nix-scribe/issues/190)) ([c32d3b7](https://github.com/Levizor/nix-scribe/commit/c32d3b7e4b2e89936cb99dc4d0a5f6444c27bd29))
* **i18n:** add i18n module contract and scanner ([#203](https://github.com/Levizor/nix-scribe/issues/203)) ([fca1d18](https://github.com/Levizor/nix-scribe/commit/fca1d1875980d1a271107971d94568b865c6c896))
* **logging:** add trace logging to context, systemctl, and package resolution ([#143](https://github.com/Levizor/nix-scribe/issues/143)) ([f02565d](https://github.com/Levizor/nix-scribe/commit/f02565d68f53b72c5a57c1beff38e1dfea146089))
* **logging:** route file logging to output directory and clean plain-text log format ([#142](https://github.com/Levizor/nix-scribe/issues/142)) ([61ff996](https://github.com/Levizor/nix-scribe/commit/61ff996f091fcb987daa0a353860b073dd7fd4e2))
* **modules:** align desktop manager package claims with upstream closures ([#131](https://github.com/Levizor/nix-scribe/issues/131)) ([#137](https://github.com/Levizor/nix-scribe/issues/137)) ([5c7678b](https://github.com/Levizor/nix-scribe/commit/5c7678b464bee904adc2b57f477454dfd95411ae))
* **modules:** append package claims to specialized modules ([#125](https://github.com/Levizor/nix-scribe/issues/125)) ([a80d143](https://github.com/Levizor/nix-scribe/commit/a80d14306e9ec544ce96cc2f3d62b579e35fd8e8))
* **nix:** generalize container test root setup for any distribution image ([#136](https://github.com/Levizor/nix-scribe/issues/136)) ([5b73d6d](https://github.com/Levizor/nix-scribe/commit/5b73d6d981c6e1e35ba6c7ffecfd508b7e31e3f5))
* **packages:** delegate repository fallback to pkgmap and restore versioned dnf detection ([#132](https://github.com/Levizor/nix-scribe/issues/132)) ([#134](https://github.com/Levizor/nix-scribe/issues/134)) ([53d043e](https://github.com/Levizor/nix-scribe/commit/53d043e399bfabd02a56abb78a0b827f75be961c))
* **packages:** implement Arch Linux PacmanManager and parser ([#93](https://github.com/Levizor/nix-scribe/issues/93)) ([#127](https://github.com/Levizor/nix-scribe/issues/127)) ([3da8816](https://github.com/Levizor/nix-scribe/commit/3da88163634637b46720c522095a9440f4efb4a7))
* **packages:** implement Fedora DnfManager ([#128](https://github.com/Levizor/nix-scribe/issues/128)) ([#130](https://github.com/Levizor/nix-scribe/issues/130)) ([4b56720](https://github.com/Levizor/nix-scribe/commit/4b567201735ae7557b030cf5d3a5b11a4bdea423))
* parse pacman log to distinguish preinstalled and explicit packages ([#133](https://github.com/Levizor/nix-scribe/issues/133)) ([#135](https://github.com/Levizor/nix-scribe/issues/135)) ([623a5a2](https://github.com/Levizor/nix-scribe/commit/623a5a26aaded930c0f6c180ff6315b3fd709bc5))
* **programs:** add openssh client module ([#20](https://github.com/Levizor/nix-scribe/issues/20)) ([#89](https://github.com/Levizor/nix-scribe/issues/89)) ([d47a78a](https://github.com/Levizor/nix-scribe/commit/d47a78ae3e9ca6bc58a92943cee3972b2ef29370))
* **time:** add time module contract and scanner ([#200](https://github.com/Levizor/nix-scribe/issues/200)) ([d5842bc](https://github.com/Levizor/nix-scribe/commit/d5842bc0a9202cab80584c03d13827f621325357))
* **tools:** add nix-scribe-probe multi-distro package archive inspector ([#195](https://github.com/Levizor/nix-scribe/issues/195)) ([24b18d2](https://github.com/Levizor/nix-scribe/commit/24b18d282166e2f7f07c5820c50fe2320c460bfc))
* **tools:** add NixModule codegen tool from nixpkgs options.json ([#175](https://github.com/Levizor/nix-scribe/issues/175)) ([a55af56](https://github.com/Levizor/nix-scribe/commit/a55af5663832818830439aebf669af5d0274f772))
* **tools:** add option metadata and declaration inspection to nix-scribe-gen ([#194](https://github.com/Levizor/nix-scribe/issues/194)) ([dada79f](https://github.com/Levizor/nix-scribe/commit/dada79f2c41acd05bbd3981a0a5c44a1c4d46dc1))
* **ui:** add Rich end-of-run summary panel and IR export artifact ([#147](https://github.com/Levizor/nix-scribe/issues/147)) ([504e818](https://github.com/Levizor/nix-scribe/commit/504e81824ea7e4917fd58f80c0dec712d279c565))
* **ui:** redesign console UX with in-place Rich progress and dynamic status ([#145](https://github.com/Levizor/nix-scribe/issues/145)) ([7d65b27](https://github.com/Levizor/nix-scribe/commit/7d65b27de4f8677f39b9dec3f0dffcf24b4a37f3)), closes [#140](https://github.com/Levizor/nix-scribe/issues/140)


### Bug Fixes

* **arguments, logger:** handle unwritable output directory and overwrite log file ([#149](https://github.com/Levizor/nix-scribe/issues/149)) ([e3212a0](https://github.com/Levizor/nix-scribe/commit/e3212a0051a1ed577f54e9fdf7636827dfbb80bb))
* **context:** confine symlink resolution inside target root ([#202](https://github.com/Levizor/nix-scribe/issues/202)) ([c7564e7](https://github.com/Levizor/nix-scribe/commit/c7564e716b6b1fef0df91f2c701c1903d5f92d64))
* **modules:** align networking.enableIPv6 and remove obsolete gdm.wayland option ([#174](https://github.com/Levizor/nix-scribe/issues/174)) ([9f11ebd](https://github.com/Levizor/nix-scribe/commit/9f11ebdebd07c795b1ca63feee281c61ff31e8b1))
* **pam:** omit unconfigured per-service PAM boolean options ([#189](https://github.com/Levizor/nix-scribe/issues/189)) ([e8d1845](https://github.com/Levizor/nix-scribe/commit/e8d18457faebe1d3b3225ef7c20e17fe610c7da3))
* **summary:** build generated artifacts tree from actual written files ([#172](https://github.com/Levizor/nix-scribe/issues/172)) ([d002d35](https://github.com/Levizor/nix-scribe/commit/d002d35be2420c2d194ba42cef8626cb1efb32da)), closes [#169](https://github.com/Levizor/nix-scribe/issues/169)


### Documentation

* **agents:** enforce parser purity, ban host probing, document top-level layout ([#201](https://github.com/Levizor/nix-scribe/issues/201)) ([4b4db78](https://github.com/Levizor/nix-scribe/commit/4b4db7825299b5c64a546a07dff87b55b36c503b))
* **agents:** replace scanner-mapper skill, refresh skills, and add add-module workflow ([#197](https://github.com/Levizor/nix-scribe/issues/197)) ([d040e10](https://github.com/Levizor/nix-scribe/commit/d040e104b6ff12162dc8ba80a69a6f1790739b2a))

## [0.1.0](https://github.com/Levizor/nix-scribe/compare/v0.1.0...v0.1.0) (2026-10-19)


### Features

* add module blacklist/whitelist filtering and singleton ModuleRegistry ([#85](https://github.com/Levizor/nix-scribe/issues/85)) ([21a0cb6](https://github.com/Levizor/nix-scribe/commit/21a0cb6761598b805f4d6f894cc67f4e0ad13858))
* **asset:** add in-memory content support to Asset ([#115](https://github.com/Levizor/nix-scribe/issues/115)) ([dd4dd7b](https://github.com/Levizor/nix-scribe/commit/dd4dd7bd77b0cc938a6b786488a03cb8a89107c9))
* **core:** add declarative package claims to ConfigFragment and NixScribe mapper ([#106](https://github.com/Levizor/nix-scribe/issues/106)) ([617e22e](https://github.com/Levizor/nix-scribe/commit/617e22eba875c6001f5e8e04f0eaa0b910eadb49))
* **core:** implement ModulePhase and ModuleScheduler for execution ordering ([#99](https://github.com/Levizor/nix-scribe/issues/99)) ([#102](https://github.com/Levizor/nix-scribe/issues/102)) ([d468eae](https://github.com/Levizor/nix-scribe/commit/d468eaeed6a201bbfc8083c0ad0bcc455fd28ed6))
* **environment:** implement environment.systemPackages module ([#92](https://github.com/Levizor/nix-scribe/issues/92)) ([#104](https://github.com/Levizor/nix-scribe/issues/104)) ([dbd9f97](https://github.com/Levizor/nix-scribe/commit/dbd9f97d5dc215f378341049bd255ca1429d5313))
* **flake:** add container rootfs test helpers ([#113](https://github.com/Levizor/nix-scribe/issues/113)) ([75a2792](https://github.com/Levizor/nix-scribe/commit/75a279231b34b15ef2a80f1ca7249bb07ba17e65))
* implement boot.kernel module ([#76](https://github.com/Levizor/nix-scribe/issues/76)) ([#83](https://github.com/Levizor/nix-scribe/issues/83)) ([85a24d3](https://github.com/Levizor/nix-scribe/commit/85a24d30b36ce8e81e8489f2d3ddf4932ad18529))
* implement PAM security module ([#16](https://github.com/Levizor/nix-scribe/issues/16)) ([f354375](https://github.com/Levizor/nix-scribe/commit/f3543756564d739bca94e52d88d6a7c326f218ba))
* implement PAM security module ([#16](https://github.com/Levizor/nix-scribe/issues/16)) ([c0393d2](https://github.com/Levizor/nix-scribe/commit/c0393d2ece9da9d94d0f6aaa66ef74789769aff0))
* implement systemd-boot loader module ([#75](https://github.com/Levizor/nix-scribe/issues/75)) ([#80](https://github.com/Levizor/nix-scribe/issues/80)) ([dc241d5](https://github.com/Levizor/nix-scribe/commit/dc241d54f45a50ab9f9ee4ac5ecdad1417dc575a))
* **loader:** add plugin loading support for custom module locations ([#86](https://github.com/Levizor/nix-scribe/issues/86)) ([#87](https://github.com/Levizor/nix-scribe/issues/87)) ([b73f81d](https://github.com/Levizor/nix-scribe/commit/b73f81d03d3adec4fd1a3aa82c23c2895327f372))
* **packages:** define PackageResolver interface and mock provider ([#91](https://github.com/Levizor/nix-scribe/issues/91)) ([#101](https://github.com/Levizor/nix-scribe/issues/101)) ([e86c78c](https://github.com/Levizor/nix-scribe/commit/e86c78c6c66539322f86229db109c6a2475c76f7))
* **packages:** implement Debian/Ubuntu AptManager and parser ([#94](https://github.com/Levizor/nix-scribe/issues/94)) ([#105](https://github.com/Levizor/nix-scribe/issues/105)) ([ad36bec](https://github.com/Levizor/nix-scribe/commit/ad36bec0d24b468f92abffb8475530591f20d657))
* **packages:** implement PackageManager and DummyPackageResolver ([#100](https://github.com/Levizor/nix-scribe/issues/100)) ([#103](https://github.com/Levizor/nix-scribe/issues/103)) ([1a5ee20](https://github.com/Levizor/nix-scribe/commit/1a5ee20343d9c291d6d6fe51aab39f0be953ed38))
* **packages:** implement packages.log audit report and claim attribution ([#117](https://github.com/Levizor/nix-scribe/issues/117)) ([c3b1858](https://github.com/Levizor/nix-scribe/commit/c3b18589ba98bdf46d8dc4d9589a658f650882e7))
* **packages:** implement PkgmapPackageResolver using pkgmap library ([#109](https://github.com/Levizor/nix-scribe/issues/109)) ([3d3ccc0](https://github.com/Levizor/nix-scribe/commit/3d3ccc098f3b57cc3882dc6c99f54852921cb1ec))
* **packages:** preserve DiscoveredPackage for unmapped packages with provenance comments ([#107](https://github.com/Levizor/nix-scribe/issues/107)) ([cc77986](https://github.com/Levizor/nix-scribe/commit/cc77986ec497428641684de5ca92256dc43332dc))
* **packages:** wire up PkgmapPackageResolver as default resolver ([#111](https://github.com/Levizor/nix-scribe/issues/111)) ([f206f11](https://github.com/Levizor/nix-scribe/commit/f206f11e6909fee054c685d0991bf2cc432b8a6f))
* **pkgmap:** choose "core" database variant in PkgmapPackageResolver ([#119](https://github.com/Levizor/nix-scribe/issues/119)) ([dd8bc39](https://github.com/Levizor/nix-scribe/commit/dd8bc39f83734d4035951435597e8ddc73deec3a))


### Bug Fixes

* add quotes ([#50](https://github.com/Levizor/nix-scribe/issues/50)) ([ec17de0](https://github.com/Levizor/nix-scribe/commit/ec17de0a39f83d2856f56ce44000011171dbab69))
* **ci:** restrict setup-uv cache glob to pyproject.toml to avoid scanning mock test root ([1f0e226](https://github.com/Levizor/nix-scribe/commit/1f0e226cb8f09b845d37e9a0b68943c3c1648252))
* escape $ characters ([a51ed66](https://github.com/Levizor/nix-scribe/commit/a51ed667634637938888e1a481f6b64ebe163edf))
* fix string value escaping in multiline strings ([#60](https://github.com/Levizor/nix-scribe/issues/60)) ([ff69073](https://github.com/Levizor/nix-scribe/commit/ff6907312cb8e1aa7c1f432991038129e500a17a))
* general fixes ([a13d73b](https://github.com/Levizor/nix-scribe/commit/a13d73bd96ada79ce214731c8f71fbcaac685e57))
* general fixes ([1343af1](https://github.com/Levizor/nix-scribe/commit/1343af1e4d7eb1516878bf0dc7ab6a679a9fb80a))
* general fixes ([1670aa6](https://github.com/Levizor/nix-scribe/commit/1670aa6a2e299a81b8c72bbf6cad5d755b01180a))
* **grub:** purge run_command mount in favor of fstab and proc mounts inspection ([5aba33f](https://github.com/Levizor/nix-scribe/commit/5aba33fb4b72359e8240e19b1713a3837a359b6e))
* **grub:** purge run_command mount in favor of fstab and proc mounts inspection ([ed7d1ac](https://github.com/Levizor/nix-scribe/commit/ed7d1acef145bbf8633ee7d80e1b393be2cf774a))
* mod 2 doesn't catch arguments ([#37](https://github.com/Levizor/nix-scribe/issues/37)) ([c73a15c](https://github.com/Levizor/nix-scribe/commit/c73a15c29b1f1b1ad9ccdce2bf69dc21d05f6051))
* **networking:** use lowercase networkmanager attribute ([#112](https://github.com/Levizor/nix-scribe/issues/112)) ([029f72d](https://github.com/Levizor/nix-scribe/commit/029f72df3c60a0d2c4492f6592dd8a8a8561e1f3))
* nix option accepts only boolean ([f3e0476](https://github.com/Levizor/nix-scribe/commit/f3e0476ae84520364bd67db699d60b288ecf3783))
* nix option accepts only boolean ([#61](https://github.com/Levizor/nix-scribe/issues/61)) ([f60129d](https://github.com/Levizor/nix-scribe/commit/f60129d0cbad9dd8d16e07dcdeffa0ad46a97f8c))
* **packages:** classify apt history.log packages as explicit ([#114](https://github.com/Levizor/nix-scribe/issues/114)) ([b3bc518](https://github.com/Levizor/nix-scribe/commit/b3bc518610b704bd14687d20a3d87ba28ccbb591))
* quote keys with dots to not break ini file type ([f13668b](https://github.com/Levizor/nix-scribe/commit/f13668b1203d83e706ef98bf7eac1cb8e2137e3b))
* refactor sudo module to pure python parser ([#35](https://github.com/Levizor/nix-scribe/issues/35)) ([f298873](https://github.com/Levizor/nix-scribe/commit/f298873d8f4b077516806ef1a8a2dc002cc9de91))
* refactor sudo module to pure python parser ([#35](https://github.com/Levizor/nix-scribe/issues/35)) ([5f73fc4](https://github.com/Levizor/nix-scribe/commit/5f73fc4394e8e3c54f9f138608aa2d517c88e635))
* remove . (test ci) ([079a4b0](https://github.com/Levizor/nix-scribe/commit/079a4b0b4da11d8e859746f54a2306fa32808af7))
* remove print from tests ([dce30fa](https://github.com/Levizor/nix-scribe/commit/dce30fa43bed6bbde0b2937437feaa0ef48a4225))
* remove unused tests ([f76dfec](https://github.com/Levizor/nix-scribe/commit/f76dfec22d294c62299d6612c79b4fcd2fb0317a))
* replace runtime proc ipv6 check with persistent sysctl config ([#68](https://github.com/Levizor/nix-scribe/issues/68)) ([a31eda5](https://github.com/Levizor/nix-scribe/commit/a31eda57719ba03e458b61370de0935718455f58))
* replace runtime proc ipv6 check with persistent sysctl config ([#68](https://github.com/Levizor/nix-scribe/issues/68)) ([e4d15ed](https://github.com/Levizor/nix-scribe/commit/e4d15ed9bb088c635f073f7411f62841b9748bba))
* **tests:** remove problematic /usr/lib symlink in mock system root ([1fbeb63](https://github.com/Levizor/nix-scribe/commit/1fbeb63c2a55231e4c9492b8fc1cd1104ab90106))
* use set ([#51](https://github.com/Levizor/nix-scribe/issues/51)) ([ed08003](https://github.com/Levizor/nix-scribe/commit/ed08003c0dce90fe25b150335cfbd7a6428e89f5))
* use set for arguments field in optino block, then just sort it in the nixfile writing ([#49](https://github.com/Levizor/nix-scribe/issues/49)) ([279cc41](https://github.com/Levizor/nix-scribe/commit/279cc41d965ce9a5c61d875176d8c5d06012ded7))


### Documentation

* add development skills ([1b7f79f](https://github.com/Levizor/nix-scribe/commit/1b7f79fc08b112739ba1c494a24421d67f5ecb7e))
* add GEMINI.md project standards and agent instructions ([#82](https://github.com/Levizor/nix-scribe/issues/82)) ([8612752](https://github.com/Levizor/nix-scribe/commit/8612752b8e3bdef3f35ed36cabdaf8daf20f6fa2))
* add nix-scribe development skills ([bdd49cc](https://github.com/Levizor/nix-scribe/commit/bdd49cc3ad8c5475848bf31ad05b19b091b8d70f))
* update documentation for scanner/mapper architecture and cli options ([#108](https://github.com/Levizor/nix-scribe/issues/108)) ([241dcab](https://github.com/Levizor/nix-scribe/commit/241dcabad047225b1524fc4b61d444264f2bc00f))
* update GEMINI.md with comprehensive user preferences and standards ([#84](https://github.com/Levizor/nix-scribe/issues/84)) ([f1c2a3f](https://github.com/Levizor/nix-scribe/commit/f1c2a3fbeb685eae65aca91fba98e7c720d27d55))


### Miscellaneous Chores

* force release version to 0.1.0 ([#124](https://github.com/Levizor/nix-scribe/issues/124)) ([7e2c130](https://github.com/Levizor/nix-scribe/commit/7e2c130fd5ac6c01a3f60dcd781fc407aab864a3))

## 0.1.0 (2026-10-19)


### Features

* add module blacklist/whitelist filtering and singleton ModuleRegistry ([#85](https://github.com/Levizor/nix-scribe/issues/85)) ([21a0cb6](https://github.com/Levizor/nix-scribe/commit/21a0cb6761598b805f4d6f894cc67f4e0ad13858))
* **asset:** add in-memory content support to Asset ([#115](https://github.com/Levizor/nix-scribe/issues/115)) ([dd4dd7b](https://github.com/Levizor/nix-scribe/commit/dd4dd7bd77b0cc938a6b786488a03cb8a89107c9))
* **core:** add declarative package claims to ConfigFragment and NixScribe mapper ([#106](https://github.com/Levizor/nix-scribe/issues/106)) ([617e22e](https://github.com/Levizor/nix-scribe/commit/617e22eba875c6001f5e8e04f0eaa0b910eadb49))
* **core:** implement ModulePhase and ModuleScheduler for execution ordering ([#99](https://github.com/Levizor/nix-scribe/issues/99)) ([#102](https://github.com/Levizor/nix-scribe/issues/102)) ([d468eae](https://github.com/Levizor/nix-scribe/commit/d468eaeed6a201bbfc8083c0ad0bcc455fd28ed6))
* **environment:** implement environment.systemPackages module ([#92](https://github.com/Levizor/nix-scribe/issues/92)) ([#104](https://github.com/Levizor/nix-scribe/issues/104)) ([dbd9f97](https://github.com/Levizor/nix-scribe/commit/dbd9f97d5dc215f378341049bd255ca1429d5313))
* **flake:** add container rootfs test helpers ([#113](https://github.com/Levizor/nix-scribe/issues/113)) ([75a2792](https://github.com/Levizor/nix-scribe/commit/75a279231b34b15ef2a80f1ca7249bb07ba17e65))
* implement boot.kernel module ([#76](https://github.com/Levizor/nix-scribe/issues/76)) ([#83](https://github.com/Levizor/nix-scribe/issues/83)) ([85a24d3](https://github.com/Levizor/nix-scribe/commit/85a24d30b36ce8e81e8489f2d3ddf4932ad18529))
* implement PAM security module ([#16](https://github.com/Levizor/nix-scribe/issues/16)) ([f354375](https://github.com/Levizor/nix-scribe/commit/f3543756564d739bca94e52d88d6a7c326f218ba))
* implement PAM security module ([#16](https://github.com/Levizor/nix-scribe/issues/16)) ([c0393d2](https://github.com/Levizor/nix-scribe/commit/c0393d2ece9da9d94d0f6aaa66ef74789769aff0))
* implement systemd-boot loader module ([#75](https://github.com/Levizor/nix-scribe/issues/75)) ([#80](https://github.com/Levizor/nix-scribe/issues/80)) ([dc241d5](https://github.com/Levizor/nix-scribe/commit/dc241d54f45a50ab9f9ee4ac5ecdad1417dc575a))
* **loader:** add plugin loading support for custom module locations ([#86](https://github.com/Levizor/nix-scribe/issues/86)) ([#87](https://github.com/Levizor/nix-scribe/issues/87)) ([b73f81d](https://github.com/Levizor/nix-scribe/commit/b73f81d03d3adec4fd1a3aa82c23c2895327f372))
* **packages:** define PackageResolver interface and mock provider ([#91](https://github.com/Levizor/nix-scribe/issues/91)) ([#101](https://github.com/Levizor/nix-scribe/issues/101)) ([e86c78c](https://github.com/Levizor/nix-scribe/commit/e86c78c6c66539322f86229db109c6a2475c76f7))
* **packages:** implement Debian/Ubuntu AptManager and parser ([#94](https://github.com/Levizor/nix-scribe/issues/94)) ([#105](https://github.com/Levizor/nix-scribe/issues/105)) ([ad36bec](https://github.com/Levizor/nix-scribe/commit/ad36bec0d24b468f92abffb8475530591f20d657))
* **packages:** implement PackageManager and DummyPackageResolver ([#100](https://github.com/Levizor/nix-scribe/issues/100)) ([#103](https://github.com/Levizor/nix-scribe/issues/103)) ([1a5ee20](https://github.com/Levizor/nix-scribe/commit/1a5ee20343d9c291d6d6fe51aab39f0be953ed38))
* **packages:** implement packages.log audit report and claim attribution ([#117](https://github.com/Levizor/nix-scribe/issues/117)) ([c3b1858](https://github.com/Levizor/nix-scribe/commit/c3b18589ba98bdf46d8dc4d9589a658f650882e7))
* **packages:** implement PkgmapPackageResolver using pkgmap library ([#109](https://github.com/Levizor/nix-scribe/issues/109)) ([3d3ccc0](https://github.com/Levizor/nix-scribe/commit/3d3ccc098f3b57cc3882dc6c99f54852921cb1ec))
* **packages:** preserve DiscoveredPackage for unmapped packages with provenance comments ([#107](https://github.com/Levizor/nix-scribe/issues/107)) ([cc77986](https://github.com/Levizor/nix-scribe/commit/cc77986ec497428641684de5ca92256dc43332dc))
* **packages:** wire up PkgmapPackageResolver as default resolver ([#111](https://github.com/Levizor/nix-scribe/issues/111)) ([f206f11](https://github.com/Levizor/nix-scribe/commit/f206f11e6909fee054c685d0991bf2cc432b8a6f))
* **pkgmap:** choose "core" database variant in PkgmapPackageResolver ([#119](https://github.com/Levizor/nix-scribe/issues/119)) ([dd8bc39](https://github.com/Levizor/nix-scribe/commit/dd8bc39f83734d4035951435597e8ddc73deec3a))


### Bug Fixes

* add quotes ([#50](https://github.com/Levizor/nix-scribe/issues/50)) ([ec17de0](https://github.com/Levizor/nix-scribe/commit/ec17de0a39f83d2856f56ce44000011171dbab69))
* **ci:** restrict setup-uv cache glob to pyproject.toml to avoid scanning mock test root ([1f0e226](https://github.com/Levizor/nix-scribe/commit/1f0e226cb8f09b845d37e9a0b68943c3c1648252))
* escape $ characters ([a51ed66](https://github.com/Levizor/nix-scribe/commit/a51ed667634637938888e1a481f6b64ebe163edf))
* fix string value escaping in multiline strings ([#60](https://github.com/Levizor/nix-scribe/issues/60)) ([ff69073](https://github.com/Levizor/nix-scribe/commit/ff6907312cb8e1aa7c1f432991038129e500a17a))
* general fixes ([a13d73b](https://github.com/Levizor/nix-scribe/commit/a13d73bd96ada79ce214731c8f71fbcaac685e57))
* general fixes ([1343af1](https://github.com/Levizor/nix-scribe/commit/1343af1e4d7eb1516878bf0dc7ab6a679a9fb80a))
* general fixes ([1670aa6](https://github.com/Levizor/nix-scribe/commit/1670aa6a2e299a81b8c72bbf6cad5d755b01180a))
* **grub:** purge run_command mount in favor of fstab and proc mounts inspection ([5aba33f](https://github.com/Levizor/nix-scribe/commit/5aba33fb4b72359e8240e19b1713a3837a359b6e))
* **grub:** purge run_command mount in favor of fstab and proc mounts inspection ([ed7d1ac](https://github.com/Levizor/nix-scribe/commit/ed7d1acef145bbf8633ee7d80e1b393be2cf774a))
* mod 2 doesn't catch arguments ([#37](https://github.com/Levizor/nix-scribe/issues/37)) ([c73a15c](https://github.com/Levizor/nix-scribe/commit/c73a15c29b1f1b1ad9ccdce2bf69dc21d05f6051))
* **networking:** use lowercase networkmanager attribute ([#112](https://github.com/Levizor/nix-scribe/issues/112)) ([029f72d](https://github.com/Levizor/nix-scribe/commit/029f72df3c60a0d2c4492f6592dd8a8a8561e1f3))
* nix option accepts only boolean ([f3e0476](https://github.com/Levizor/nix-scribe/commit/f3e0476ae84520364bd67db699d60b288ecf3783))
* nix option accepts only boolean ([#61](https://github.com/Levizor/nix-scribe/issues/61)) ([f60129d](https://github.com/Levizor/nix-scribe/commit/f60129d0cbad9dd8d16e07dcdeffa0ad46a97f8c))
* **packages:** classify apt history.log packages as explicit ([#114](https://github.com/Levizor/nix-scribe/issues/114)) ([b3bc518](https://github.com/Levizor/nix-scribe/commit/b3bc518610b704bd14687d20a3d87ba28ccbb591))
* quote keys with dots to not break ini file type ([f13668b](https://github.com/Levizor/nix-scribe/commit/f13668b1203d83e706ef98bf7eac1cb8e2137e3b))
* refactor sudo module to pure python parser ([#35](https://github.com/Levizor/nix-scribe/issues/35)) ([f298873](https://github.com/Levizor/nix-scribe/commit/f298873d8f4b077516806ef1a8a2dc002cc9de91))
* refactor sudo module to pure python parser ([#35](https://github.com/Levizor/nix-scribe/issues/35)) ([5f73fc4](https://github.com/Levizor/nix-scribe/commit/5f73fc4394e8e3c54f9f138608aa2d517c88e635))
* remove . (test ci) ([079a4b0](https://github.com/Levizor/nix-scribe/commit/079a4b0b4da11d8e859746f54a2306fa32808af7))
* remove print from tests ([dce30fa](https://github.com/Levizor/nix-scribe/commit/dce30fa43bed6bbde0b2937437feaa0ef48a4225))
* remove unused tests ([f76dfec](https://github.com/Levizor/nix-scribe/commit/f76dfec22d294c62299d6612c79b4fcd2fb0317a))
* replace runtime proc ipv6 check with persistent sysctl config ([#68](https://github.com/Levizor/nix-scribe/issues/68)) ([a31eda5](https://github.com/Levizor/nix-scribe/commit/a31eda57719ba03e458b61370de0935718455f58))
* replace runtime proc ipv6 check with persistent sysctl config ([#68](https://github.com/Levizor/nix-scribe/issues/68)) ([e4d15ed](https://github.com/Levizor/nix-scribe/commit/e4d15ed9bb088c635f073f7411f62841b9748bba))
* **tests:** remove problematic /usr/lib symlink in mock system root ([1fbeb63](https://github.com/Levizor/nix-scribe/commit/1fbeb63c2a55231e4c9492b8fc1cd1104ab90106))
* use set ([#51](https://github.com/Levizor/nix-scribe/issues/51)) ([ed08003](https://github.com/Levizor/nix-scribe/commit/ed08003c0dce90fe25b150335cfbd7a6428e89f5))
* use set for arguments field in optino block, then just sort it in the nixfile writing ([#49](https://github.com/Levizor/nix-scribe/issues/49)) ([279cc41](https://github.com/Levizor/nix-scribe/commit/279cc41d965ce9a5c61d875176d8c5d06012ded7))


### Documentation

* add development skills ([1b7f79f](https://github.com/Levizor/nix-scribe/commit/1b7f79fc08b112739ba1c494a24421d67f5ecb7e))
* add GEMINI.md project standards and agent instructions ([#82](https://github.com/Levizor/nix-scribe/issues/82)) ([8612752](https://github.com/Levizor/nix-scribe/commit/8612752b8e3bdef3f35ed36cabdaf8daf20f6fa2))
* add nix-scribe development skills ([bdd49cc](https://github.com/Levizor/nix-scribe/commit/bdd49cc3ad8c5475848bf31ad05b19b091b8d70f))
* update documentation for scanner/mapper architecture and cli options ([#108](https://github.com/Levizor/nix-scribe/issues/108)) ([241dcab](https://github.com/Levizor/nix-scribe/commit/241dcabad047225b1524fc4b61d444264f2bc00f))
* update GEMINI.md with comprehensive user preferences and standards ([#84](https://github.com/Levizor/nix-scribe/issues/84)) ([f1c2a3f](https://github.com/Levizor/nix-scribe/commit/f1c2a3fbeb685eae65aca91fba98e7c720d27d55))
