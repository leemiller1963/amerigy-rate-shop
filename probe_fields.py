# Temporary: print field names each supplier API returns (no secrets, no customer data).
import json, requests, amerigy_rate_scraper as s
def show(name, obj):
    print(f"== {name} keys:", sorted(obj.keys()) if isinstance(obj, dict) else type(obj))
    if isinstance(obj, dict):
        print("   sample:", {k: obj[k] for k in obj if any(t in k.lower() for t in ("kwh","rate","price","term","efl","fact","url","fee","cancel","yrac","tos","doc","name","title","base","credit","min"))})
H={"User-Agent":"Mozilla/5.0"}
try:
    d=requests.get(s.BKV_API_URL,params={"Key":s.BKV_API_KEY,"Zip":"75901","PromoCode":s.BKV_PROMO,"CustomerTypeID":"1"},headers=H,timeout=20).json()
    show("BKV block", d[0]); show("BKV plan", d[0]["Plans"][0])
except Exception as e: print("BKV err", e)
try:
    d=requests.get("http://35.174.234.23:8084/api/broker/GetPlans",params={"Key":s.CHARIOT_API_KEY,"Zip":"75901","PromoCode":s.CHARIOT_PROMO,"CustomerTypeID":"1"},headers=H,timeout=20).json()
    show("Chariot plan", d[0]["Plans"][0])
except Exception as e: print("Chariot err", e)
try:
    d=requests.post(f"{s.ATLANTIC_API_BASE}/GetRates",json={"request":{"postal_code":"75901","promo_code":s.ATLANTIC_PROMO,"commodity":"Electric"}},auth=(s.ATLANTIC_USER,s.ATLANTIC_PASS),timeout=20).json()
    show("Atlantic offer", d["response"][0])
except Exception as e: print("Atlantic err", e)
try:
    d=requests.post(s.APGE_API_URL,json={"CampaignName":s.APGE_CAMPAIGN,"DeploymentEndpointName":"API","Ldc":"ONC","IsRenewal":False},headers={"ApiKey":s.APGE_API_KEY},timeout=20).json()
    show("APGE offer", d["data"]["availableCampaignOffers"][0])
except Exception as e: print("APGE err", e)
