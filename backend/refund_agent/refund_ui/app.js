const el=id=>document.getElementById(id)
const money=paise=>new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR"}).format(paise/100)
const form=document.querySelector("form")
const order=el("order"), reason=el("reason")
let orders=[], pending=false
const selected=()=>orders.find(o=>o.order_id===order.value)
function update(){
  el("result").hidden=true
  el("guide").hidden=false
  el("error").textContent=""
  const o=selected()
  el("summary").hidden=!o
  if(!o)return
  el("state").textContent=o.state==="delivered"?"Delivered "+o.days_since_delivery+" days ago":o.state==="cancelled"?"Cancelled":"Shipped"
  el("amount").textContent=money(o.amount_paise)
}
order.onchange=()=>{reason.value="";update()}
reason.onchange=update
el("reset").onclick=()=>{form.reset();update();order.focus()}
function denial(o){
  if(o.state==="shipped")return "Your order is still on the way. Please check again after delivery."
  if(o.state==="cancelled")return "Select the cancellation reason for this order."
  if(o.days_since_delivery>7)return "This order was delivered "+o.days_since_delivery+" days ago, outside the 7-day refund window."
  return "The selected reason is outside the demo policy for delivered orders."
}
function show(data,o){
  const fresh=data.status==="simulated_refund"
  const duplicate=data.status==="already_refunded"
  el("tag").className=fresh?"":"neutral"
  el("tag").textContent=o.order_id
  el("title").textContent=fresh?"Refund approved":duplicate?"Already refunded":"Refund declined"
  el("description").textContent=fresh?"Your simulated refund has been recorded.":duplicate?
    "A simulated refund of "+money(data.amount_paise)+" is already recorded. No second refund was issued.":denial(o)
  el("new").textContent=money(data.new_refund_paise)
  el("warning").hidden=data.model_confirmed
  el("tools").textContent=data.tools.join(" → ")
  document.querySelector("details").open=false
  el("ids").replaceChildren(...data.request_ids.map(id=>{
    const line=document.createElement("code")
    line.textContent=id
    return line
  }))
  el("guide").hidden=true
  el("result").hidden=false
  el("result").scrollIntoView({block:"nearest"})
}
form.onsubmit=async e=>{
  e.preventDefault()
  if(pending||!selected()||!reason.value)return
  const o=selected()
  update()
  pending=order.disabled=reason.disabled=el("submit").disabled=true
  el("submit").textContent="Checking your order…"
  try{
    const response=await fetch("/refund",{method:"POST",headers:{"Content-Type":"application/json","X-Tomato-Demo":"refund"},
      body:JSON.stringify({order:o.order_id,reason:reason.value}),redirect:"error"})
    const data=await response.json()
    if(!response.ok){
      el("error").textContent=typeof data.detail==="string"?data.detail:"Check your order and reason."
      return
    }
    show(data,o)
  }catch{
    el("error").textContent="Could not confirm the decision. Retrying the same order cannot create a second refund."
  }finally{
    pending=order.disabled=reason.disabled=el("submit").disabled=false
    el("submit").textContent="Submit refund request →"
  }
}
fetch("/orders").then(r=>r.json()).then(rows=>{
  orders=rows
  order.replaceChildren(new Option("Choose an order",""),...rows.map(o=>new Option(o.order_id,o.order_id)))
  order.disabled=el("submit").disabled=false
}).catch(()=>{el("error").textContent="Orders unavailable. Reload the page."})
