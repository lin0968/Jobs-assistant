'use strict';
// electron-builder afterPack hook (Windows): set the exe's icon and version strings with resedit (pure
// JavaScript), because electron-builder's own rcedit step needs Wine on Linux.
const fs = require('fs');
const path = require('path');
const cfg = require('../app.config.json');

module.exports = async function afterPack(context) {
  if (context.electronPlatformName !== 'win32') return;
  const ResEdit = await import('resedit');
  const PE = ResEdit.NtExecutable ? ResEdit : await import('pe-library');
  const exe = path.join(context.appOutDir, `${cfg.executableName}.exe`);
  const version = context.packager.appInfo.version;
  const exeObj = PE.NtExecutable.from(fs.readFileSync(exe), { ignoreCert: true });
  const res = PE.NtExecutableResource.from(exeObj);

  const icon = ResEdit.Data.IconFile.from(fs.readFileSync(path.join(__dirname, '..', 'build', 'icon.ico')));
  const groups = ResEdit.Resource.IconGroupEntry.fromEntries(res.entries);
  if (!groups.length) throw new Error('after-pack: no icon group in the exe');
  ResEdit.Resource.IconGroupEntry.replaceIconsForResource(res.entries, groups[0].id, groups[0].lang,
    icon.icons.map((i) => i.data));

  const vi = ResEdit.Resource.VersionInfo.fromEntries(res.entries)[0];
  const parts = version.split('.').map((n) => parseInt(n, 10) || 0).concat([0, 0, 0, 0]).slice(0, 4);
  vi.setFileVersion(...parts);
  vi.setProductVersion(...parts);
  for (const lang of vi.getAllLanguagesForStringValues()) {
    vi.setStringValues(lang, {
      FileDescription: cfg.productName,
      ProductName: cfg.productName,
      CompanyName: cfg.publisher,
      LegalCopyright: `© ${cfg.publisher}`,
      InternalName: cfg.executableName,
      OriginalFilename: `${cfg.executableName}.exe`,
      FileVersion: version,
      ProductVersion: version,
    });
  }
  vi.outputToResourceEntries(res.entries);
  res.outputResource(exeObj);
  fs.writeFileSync(exe, Buffer.from(exeObj.generate()));
  console.log(`  • after-pack: icon and version info set in ${path.basename(exe)} (${version})`);
};
