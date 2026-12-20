import fs from 'node:fs';
import solc from 'solc';
const input={language:'Solidity',sources:{'ChronoVault.sol':{content:fs.readFileSync('contracts/ChronoVault.sol','utf8')}},settings:{evmVersion:'shanghai',optimizer:{enabled:true,runs:200},outputSelection:{'*':{'*':['abi','evm.bytecode.object']}}}};
const out=JSON.parse(solc.compile(JSON.stringify(input)));
for(const e of out.errors??[]){console.error(e.formattedMessage);if(e.severity==='error')process.exitCode=1;}
if(process.exitCode)process.exit(1);
const contract=out.contracts['ChronoVault.sol'].ChronoVault;
fs.mkdirSync('artifacts',{recursive:true});
fs.writeFileSync('artifacts/ChronoVault.json',JSON.stringify({abi:contract.abi,bytecode:'0x'+contract.evm.bytecode.object},null,2));
console.log('Compiled ChronoVault.sol');
