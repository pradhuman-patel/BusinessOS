import test from "node:test";
import assert from "node:assert/strict";
import {compatibleRows} from "./src/expenseDetails.ts";

const item={source:"Credit card",category:"Supplies",minor:"2500"};
const purchase={source:item.source,decision:item.category,account_name:"Hotel card",description:"Vendor",amount:"-2500",posted:"2026-01-15",status:"Posted"};
const rows=[purchase,{...purchase,status:"Historical expense"},{...purchase,status:"Category refund",amount:"500"},{...purchase,status:"Reversed"},{...purchase,posted:"2025-12-31"},{...purchase,posted:"2026-02-01"},{...purchase,source:"Bank"},{...purchase,decision:"Payroll"}];
test("summary-only reports show verified activity with signed refunds",()=>{
 const details=compatibleRows({...item,minor:"4500"},rows,"2026-01-01","2026-01-31",true);
 assert.deepEqual(details.map(t=>t.minor),["2500","2500","-500"]);
 assert.deepEqual(details[0],{date:"2026-01-15",account:"Hotel card",description:"Vendor",minor:"2500"});
});
test("posted results exclude historical labels and incomplete activity is withheld",()=>{
 assert.equal(compatibleRows(item,rows.slice(0,2),"2026-01-01","2026-01-31",false).length,1);
 assert.equal(compatibleRows(item,rows,"2026-01-01","2026-01-31",true),undefined);
});
