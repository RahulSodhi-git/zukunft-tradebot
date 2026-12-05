const fs=require('node:fs'),assert=require('node:assert/strict');
for(const file of ['account.html','payment.html','index.html','zukunft-trading.html']){
  const html=fs.readFileSync(file,'utf8');let count=0;
  for(const match of html.matchAll(/<script\b[^>]*src="([^"?]+)(?:\?[^\"]*)?"[^>]*>/g)){
    if(!/^https?:/.test(match[1])){new Function(fs.readFileSync(match[1],'utf8'));count++;}
  }
  for(const match of html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)){
    if(match[1].trim()){new Function(match[1]);count++;}
  }
  assert.ok(count>0,file+' must contain parseable inline JavaScript');
}
const account=fs.readFileSync('account.html','utf8');
assert.match(account,/name="accountType" value="starter_demo"/);
assert.match(account,/name="accountType" value="pro_live"/);
assert.match(account,/dob:accountType==='pro_live'\?\$\('dob'\)\.value:null/);
assert.ok(!account.includes("api('/payments/"));
assert.ok(!account.includes('one-time $100'));
for(const page of ['index.html','zukunft-trading.html']){
  const html=fs.readFileSync(page,'utf8');
  assert.ok(!html.includes('Pro is $100 per month'));
  assert.ok(!html.includes('one-time $100 Pro activation'));
}
console.log('PASS: Demo/Live signup controls, nullable Demo fields, no payment redirect, consistent marketing copy and all inline scripts parsed.');
