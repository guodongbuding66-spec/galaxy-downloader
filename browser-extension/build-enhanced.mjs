// Run from repository root after pnpm install --frozen-lockfile.
import {cp,mkdir,readFile,writeFile,rm} from "node:fs/promises";
import {resolve} from "node:path";
const root=resolve("browser-extension");
const firefox=process.argv.includes("--firefox");
const out=resolve(root,"dist",firefox?"firefox-enhanced":"chromium-enhanced");
const runtime=["background.js","candidate-browser.js","content.js","dynamic-scan.js","element-actions.js","media-core.js","settings-core.js","handoff-policy.js","auto-handoff.js","options.html","options.css","options.js","page-probe.js","download-center.js","download-center-core.js","media-lab.js","media-lab-core.js","post-assets.js","stream-core.js","native-client.js"];
await rm(out,{recursive:true,force:true});await mkdir(out,{recursive:true});
for(const name of runtime){let source=await readFile(resolve(root,name),"utf8");if(firefox)source=source.replaceAll("chrome.","browser.").replaceAll("Chrome 下载","浏览器下载");await writeFile(resolve(out,name),source);}
await cp(resolve(root,firefox?"manifest.firefox.json":"manifest.json"),resolve(out,"manifest.json"));
await mkdir(resolve(out,"vendor"),{recursive:true});
await cp(resolve("node_modules/@ffmpeg/ffmpeg/dist/esm"),resolve(out,"vendor/ffmpeg"),{recursive:true});
await cp(resolve("node_modules/@ffmpeg/core/dist/esm"),resolve(out,"vendor/core"),{recursive:true});
await cp(resolve("node_modules/jszip/dist/jszip.min.js"),resolve(out,"vendor/jszip.min.js"));
const ocrModules=process.env.GALAXY_OCR_NODE_MODULES;
if(ocrModules){
  const target=resolve(out,"vendor/ocr");await mkdir(resolve(target,"lang"),{recursive:true});
  for(const name of ["tesseract.min.js","worker.min.js"])await cp(resolve(ocrModules,"tesseract.js/dist",name),resolve(target,name));
  await cp(resolve(ocrModules,"tesseract.js-core"),resolve(target,"core"),{recursive:true});
  for(const lang of ["eng","chi_sim"])await cp(resolve(ocrModules,"@tesseract.js-data",lang,"4.0.0_best_int",lang+".traineddata.gz"),resolve(target,"lang",lang+".traineddata.gz"));
  for(const pkg of ["tesseract.js","tesseract.js-core","@tesseract.js-data/eng","@tesseract.js-data/chi_sim"]){const name=pkg.replaceAll("/","-");for(const file of ["LICENSE","LICENSE.md","package.json"]){try{await cp(resolve(ocrModules,pkg,file),resolve(target,name+"-"+file));}catch(error){if(error.code!=="ENOENT")throw error;}}}
}
for(const pkg of ["ffmpeg","core"]){const base=resolve("node_modules/@ffmpeg",pkg);for(const name of ["LICENSE","package.json"]){try{await cp(resolve(base,name),resolve(out,"vendor",pkg,name));}catch(error){if(error.code!=="ENOENT")throw error;}}}
console.log("Enhanced unpacked extension:",out);
