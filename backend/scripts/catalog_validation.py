"""Generate a blinded catalog audit and analyze completed independent reviews."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score

SEED = 20261226
LABELS = ("phone", "laptop", "watch", "refrigerator", "other", "uncertain")


def generate(source, catalog, dest, accepted_n=40, rejected_n=80):
    raw = pd.read_parquet(source)[["product_id","product_title"]].copy()
    raw["product_id"] = raw.product_id.astype(str)
    selected = pd.read_csv(catalog,dtype={"product_id":str})[["product_id","category"]]
    if not raw.product_id.is_unique or not selected.product_id.is_unique:
        raise ValueError("Product IDs must be unique.")
    if not set(selected.product_id).issubset(raw.product_id):
        raise ValueError("Catalog not contained in candidate export.")
    frame = raw.merge(selected, on="product_id",how="left",validate="one_to_one")
    frame["stratum"] = frame.category.fillna("excluded")
    rng = np.random.default_rng(SEED)
    sample=[]
    for stratum,group in frame.groupby("stratum"):
        group=group.sort_values("product_id").reset_index(drop=True)
        size=min(len(group),rejected_n if stratum=="excluded" else accepted_n)
        taken=group.iloc[rng.choice(len(group),size=size,replace=False)].copy()
        taken["population"]=len(group)
        taken["sample_size"]=size
        sample.append(taken)
    sample=pd.concat(sample,ignore_index=True).sample(frac=1,random_state=SEED).reset_index(drop=True)
    sample["audit_id"]=[f"A{i:04d}" for i in range(1,len(sample)+1)]
    dest.mkdir(parents=True,exist_ok=True)
    sample[["audit_id","product_id","stratum","population","sample_size"]].to_csv(dest/"audit_key.csv",index=False)
    blind=sample[["audit_id","product_title"]].copy()
    blind["review_label"]=""
    blind["review_note"]=""
    blind.to_csv(dest/"review_template.csv",index=False)
    print(sample.stratum.value_counts().to_string())


def load_review(path,key):
    frame=pd.read_csv(path,dtype=str).fillna("")
    if not frame.audit_id.is_unique or set(frame.audit_id)!=set(key.audit_id):
        raise ValueError(f"{path}: missing/duplicate audit IDs.")
    frame["review_label"]=frame.review_label.str.strip().str.lower()
    if not frame.review_label.isin(LABELS).all():
        raise ValueError(f"{path}: all rows require a valid review label.")
    return frame.set_index("audit_id").review_label


def analyze(key_path,a_path,b_path,dest,adjudicated=None):
    key=pd.read_csv(key_path,dtype={"audit_id":str,"product_id":str})
    a,b=load_review(a_path,key),load_review(b_path,key)
    key=key.set_index("audit_id")
    key["review_a"]=a;key["review_b"]=b
    dest.mkdir(parents=True,exist_ok=True)
    key["agreement"]=key.review_a.eq(key.review_b)
    determinate=key.review_a.ne("uncertain")&key.review_b.ne("uncertain")
    kappa=float(cohen_kappa_score(key.loc[determinate,"review_a"],key.loc[determinate,"review_b"])) if determinate.any() else np.nan
    disagreements=key[~key.agreement|~determinate]
    disagreements[["review_a","review_b"]].to_csv(dest/"requires_adjudication.csv")
    pd.DataFrame([{"reviewed":len(key),"raw_agreement":key.agreement.mean(),
                   "determinate_pairs":int(determinate.sum()),"kappa_determinate":kappa,
                   "requires_adjudication":len(disagreements)}]).to_csv(dest/"inter_rater_agreement.csv",index=False)
    if adjudicated is None and len(disagreements):
        print("Adjudication required; no final classification estimate computed.")
        return
    final=load_review(adjudicated,key.reset_index()) if adjudicated else a
    if final.eq("uncertain").any():
        raise ValueError("Resolve uncertainty before final classification estimates.")
    key["final_label"]=final
    predicted=key.stratum.replace({"excluded":"other"})
    key["correct"]=predicted.eq(key.final_label)
    summary=key.groupby("stratum").agg(population=("population","first"),n=("sample_size","first"),correct=("correct","sum"),agreement=("agreement","mean"))
    summary["correct_rate"]=summary.correct/summary.n
    summary.to_csv(dest/"stratum_results.csv",float_format="%.6f")
    key["weight"]=key.population/key.sample_size
    accepted=key.stratum.ne("excluded")
    # Weighted estimates apply only to the 12,642 pre-screened candidates.
    metrics={"candidate_weighted_accuracy":float(np.average(key.correct,weights=key.weight)),
             "accepted_weighted_precision":float(np.average(key.loc[accepted,"correct"],weights=key.loc[accepted,"weight"])),
             "rejected_device_fraction":float((key.loc[~accepted,"final_label"]!="other").mean())}
    pd.DataFrame([metrics]).to_csv(dest/"weighted_estimates.csv",index=False)
    key.to_csv(dest/"review_results.csv")
    print(metrics)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    g=sub.add_parser("generate")
    for name in ("source","catalog","dest"): g.add_argument("--"+name,type=Path,required=True)
    a=sub.add_parser("analyze")
    for name in ("key","review-a","review-b","dest"): a.add_argument("--"+name,type=Path,required=True)
    a.add_argument("--adjudicated",type=Path)
    args=p.parse_args()
    if args.action=="generate": generate(args.source,args.catalog,args.dest)
    else: analyze(args.key,args.review_a,args.review_b,args.dest,args.adjudicated)


if __name__=="__main__":
    main()
