"""Deterministic mock integration. This adapter never touches the ledger."""
import json


def demo_turn(request):
    if len(request.messages) not in (2, 4, 6) or request.messages[0].role != "system":
        return None
    if not (request.messages[0].content or "").startswith("Tomato refund sandbox v1. "):
        return None
    try:
        order = json.loads(request.messages[1].content)["order_id"]
        if not isinstance(order,str) or order not in {f"ORD-100{i}" for i in range(1,6)}:
            return None
        if getattr(request, "tools", None):
            name = request.tools[0].function.name
            if (len(request.tools)!=1 or (len(request.messages),name)
                    not in ((2,"get_order"),(4,"issue_refund"))):
                return None
            return {"tool_calls":[{"id":"call_"+name,"type":"function","function":{
                "name":name,"arguments":json.dumps({"order_id":order})}}]}
        if request.messages[-1].role == "tool":
            status = json.loads(request.messages[-1].content)["status"]
            if status in ("denied","simulated_refund","already_refunded"):
                return {"content":status}
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return None
