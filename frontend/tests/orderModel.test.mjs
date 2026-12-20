import test from "node:test";
import assert from "node:assert/strict";
import {readMessage,validateDraft} from "../src/orderModel.ts";

const clock=new Date("2026-12-20T19:15:00Z");
const parse=text=>readMessage(text,clock);
for(const [input,product,qty,time] of [
  ["24 cocoa cupcakes tomorrow at 6 pm","Cocoa cupcakes","24","18:00"],
  ["Kal shaam 6 baje do dozen strawberry cupcakes chahiye","Berry cupcakes","24","18:00"],
  ["Ek chocolate cake kal 7:30 pm eggless","Chocolate cake","1","19:30"],
  ["please send 12 choco cup cakes tomorrow 18:15","Cocoa cupcakes","12","18:15"],
  ["tomorrow 2 chocolate truffle cakes by 7 pm","Chocolate cake","2","19:00"],
  ["12 strawbery cupcakes tomorrow at 6 pm","Berry cupcakes","12","18:00"],
  ["half a dozen berry cupcakes tomorrow at 12 pm","Berry cupcakes","6","12:00"]
])test(input,()=>{
 const d=parse(input);
 assert.deepEqual([d.product,d.qty,d.day,d.time],[product,qty,"2026-12-22",time]);
 assert.equal(validateDraft(d,clock),"");
});
test("unclear products require clarification",()=>{
 for(const msg of ["cupcakes","cake","vanilla cupcakes","red velvet cake","chocolate cookies","vanilla chocolate cupcakes","chocolate","cookies","brownies"])assert.equal(parse("12 "+msg).product,"",msg);
});
test("reject mixed orders, changes, invalid dates and decimal quantities",()=>{
 for(const text of ["2 berry cupcakes and 12 cocoa cupcakes","cancel 1 chocolate cake","31 feb 2 chocolate cakes","1.5 chocolate cakes"])assert.throws(()=>parse(text),undefined,text);
});
test("ambiguous, past and closed times stay unconfirmed",()=>{
 for(const text of ["12 cocoa cupcakes","12 cocoa cupcakes today 12 am","2 chocolate cakes tomorrow 6:13 pm","73 berry cupcakes tomorrow 6 pm","7 chocolate cakes tomorrow 5 pm"])assert.ok(validateDraft(parse(text),clock),text);
});
test("Christmas Eve, eggless and clock rollover",()=>{
 const d=parse("1 eggless chocolate cake on Christmas Eve by 5 pm");
 assert.equal(d.day,"2026-12-24");assert.match(d.note,/Eggless/);
 assert.equal(readMessage("24 Dec 6 pm",new Date("2026-12-30T00:00Z")).day,"2027-12-24");
});
