const fs=require("node:fs")
const validator=require("gltf-validator")
const file=fs.readFileSync(process.argv[2])
validator.validateBytes(new Uint8Array(file),{maxIssues:25}).then(r=>{
 fs.writeFileSync(process.argv[3],JSON.stringify(r,null,2))
 console.log(r.issues.numErrors,r.issues.numWarnings,r.issues.messages.slice(0,3))
 if(r.issues.numErrors)process.exitCode=1
})
