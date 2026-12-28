import { ArrowRight, Lock, Play, Plus, Sparkles, Trash2 } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Campaign, CampaignCreate } from "../api/types";
import { Badge, Button, cx, Empty, ErrorNotice, KeyValue, Loading, Mono, Notice, PageHeader, Section, Table } from "../components/ui";
import demoBrief from "../data/demoBrief.json";
import { stageSummary } from "../lib/events";
import { formatDateTime, shortHash } from "../lib/format";
import { useAsync } from "../lib/hooks";

type Form = {
  business_name: string;
  location: string;
  product: string;
  objective: CampaignCreate["objective"];
  target_audience: string;
  creative_style: NonNullable<CampaignCreate["creative_style"]>;
  currency: NonNullable<CampaignCreate["currency"]>;
  original_price: string;
  discount_percent: string;
  sale_price: string;
  start_date: string;
  end_date: string;
  call_to_action: string;
  website: string;
  duration_seconds: "15" | "20" | "30";
  video_format: NonNullable<CampaignCreate["video_format"]>;
  brand_colors: string[];
};

const EMPTY: Form = {
  business_name: "",
  location: "",
  product: "",
  objective: "product_promotion",
  target_audience: "",
  creative_style: "lifestyle",
  currency: "USD",
  original_price: "",
  discount_percent: "",
  sale_price: "",
  start_date: "",
  end_date: "",
  call_to_action: "",
  website: "",
  duration_seconds: "15",
  video_format: "9:16",
  brand_colors: ["#047857"],
};

/** The exact brief used by the backend demos (backend/app/campaigns/demo.py, parity-tested). */
function demoForm(): Form {
  const d = demoBrief as Record<string, unknown>;
  const s = (k: string) => (d[k] === null || d[k] === undefined ? "" : String(d[k]));
  return {
    ...EMPTY,
    business_name: s("business_name"),
    location: s("location"),
    product: s("product"),
    objective: s("objective") as Form["objective"],
    target_audience: s("target_audience"),
    creative_style: s("creative_style") as Form["creative_style"],
    currency: s("currency") as Form["currency"],
    original_price: s("original_price"),
    discount_percent: s("discount_percent"),
    sale_price: s("sale_price"),
    start_date: s("start_date"),
    end_date: s("end_date"),
    call_to_action: s("call_to_action"),
    website: s("website"),
    duration_seconds: s("duration_seconds") as Form["duration_seconds"],
    video_format: s("video_format") as Form["video_format"],
    brand_colors: (d.brand_colors as string[]) ?? EMPTY.brand_colors,
  };
}

function toBrief(f: Form): CampaignCreate {
  const opt = (v: string) => (v.trim() === "" ? null : v.trim());
  return {
    business_name: f.business_name.trim(),
    location: opt(f.location),
    product: f.product.trim(),
    objective: f.objective,
    target_audience: f.target_audience.trim(),
    brand_colors: f.brand_colors,
    currency: f.currency,
    original_price: opt(f.original_price),
    discount_percent: opt(f.discount_percent),
    sale_price: opt(f.sale_price),
    start_date: f.start_date,
    end_date: f.end_date,
    call_to_action: f.call_to_action.trim(),
    website: opt(f.website),
    duration_seconds: Number(f.duration_seconds) as 15 | 20 | 30,
    video_format: f.video_format,
    creative_style: f.creative_style,
  };
}

function Field({ label, name, error, hint, children }: { label: string; name: string; error?: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={name} className="mb-1.5 block text-label font-medium text-text">
        {label}
      </label>
      {children}
      {hint && !error && <p className="mt-1.5 text-meta text-muted">{hint}</p>}
      {error && (
        <p id={`${name}-error`} className="mt-1.5 text-label font-medium text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

const inputClass = (invalid: boolean) =>
  cx(
    "min-h-12 w-full rounded-lg border bg-white px-3.5 py-2 text-body text-text placeholder:text-faint focus:outline-none focus-visible:ring-2 focus-visible:ring-brand",
    invalid ? "border-red-400" : "border-line-strong",
  );

function BriefForm({ onCreated }: { onCreated: (c: Campaign) => void }) {
  const [form, setForm] = useState<Form>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [general, setGeneral] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));
  const text = (key: keyof Form, props: Record<string, unknown> = {}) => ({
    id: key,
    name: key,
    value: form[key] as string,
    onChange: (e: { target: { value: string } }) => set(key, e.target.value as never),
    "aria-invalid": Boolean(errors[key]),
    "aria-describedby": errors[key] ? `${key}-error` : undefined,
    className: inputClass(Boolean(errors[key])),
    ...props,
  });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    setGeneral(null);
    try {
      onCreated(await api.createCampaign(toBrief(form)));
    } catch (err) {
      if (err instanceof ApiError && err.fieldErrors.length) {
        const byField: Record<string, string> = {};
        const unplaced: string[] = [];
        for (const fe of err.fieldErrors) {
          const field = typeof fe.loc[1] === "string" ? fe.loc[1] : null;
          if (field && field in form) byField[field] = fe.msg.replace(/^Value error, /, "");
          else unplaced.push(fe.msg.replace(/^Value error, /, ""));
        }
        setErrors(byField);
        if (unplaced.length) setGeneral(new Error(unplaced.join(" ")));
      } else {
        setGeneral(err);
      }
    } finally {
      setBusy(false);
    }
  }

  function loadDemo() {
    setForm(demoForm());
    setErrors({});
    setGeneral(null);
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-8">
      {!form.business_name ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-brand-soft px-5 py-4">
          <div>
            <p className="text-sub font-semibold text-text">New here? Start with the demo brief.</p>
            <p className="mt-0.5 text-body text-muted">Fills every field with the synthetic Macny Fashion campaign (30% off summer dresses, Harare).</p>
          </div>
          <Button type="button" variant="primary" icon={<Sparkles className="size-4" aria-hidden />} onClick={loadDemo}>
            Load Macny Fashion demo
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-body text-muted">Prices, discount, dates and call to action are locked when you submit.</p>
          <Button type="button" variant="ghost" icon={<Sparkles className="size-4" aria-hidden />} onClick={loadDemo}>
            Reload demo
          </Button>
        </div>
      )}

      <fieldset className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        <legend className="mb-3 text-sub font-semibold text-text">Business</legend>
        <Field label="Business name" name="business_name" error={errors.business_name}>
          <input {...text("business_name", { required: true, maxLength: 60 })} />
        </Field>
        <Field label="Product" name="product" error={errors.product}>
          <input {...text("product", { required: true, maxLength: 60 })} />
        </Field>
        <Field label="Objective" name="objective" error={errors.objective}>
          <select {...text("objective")}>
            <option value="product_promotion">Product promotion</option>
            <option value="seasonal_sale">Seasonal sale</option>
            <option value="brand_awareness">Brand awareness</option>
            <option value="event_promotion">Event promotion</option>
          </select>
        </Field>
        <Field label="Target audience" name="target_audience" error={errors.target_audience}>
          <input {...text("target_audience", { required: true, maxLength: 160 })} />
        </Field>
      </fieldset>

      <fieldset className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <legend className="mb-3 text-sub font-semibold text-text">Offer (locked facts)</legend>
        <Field label="Currency" name="currency" error={errors.currency}>
          <select {...text("currency")}>
            {["USD", "EUR", "GBP", "ZAR", "ZWG"].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </Field>
        <Field label="Original price" name="original_price" error={errors.original_price}>
          <input {...text("original_price", { inputMode: "decimal", placeholder: "e.g. 50" })} />
        </Field>
        <Field label="Discount %" name="discount_percent" error={errors.discount_percent}>
          <input {...text("discount_percent", { inputMode: "decimal", placeholder: "e.g. 30" })} />
        </Field>
        <Field label="Final price" name="sale_price" error={errors.sale_price} hint="Leave blank to compute; must match if given">
          <input {...text("sale_price", { inputMode: "decimal", placeholder: "e.g. 35" })} />
        </Field>
        <Field label="Start date" name="start_date" error={errors.start_date}>
          <input type="date" {...text("start_date", { required: true })} />
        </Field>
        <Field label="End date" name="end_date" error={errors.end_date}>
          <input type="date" {...text("end_date", { required: true })} />
        </Field>
        <div className="sm:col-span-2">
          <Field label="Call to action" name="call_to_action" error={errors.call_to_action} hint="Weekday names must fall within the campaign dates">
            <input {...text("call_to_action", { required: true, maxLength: 60 })} />
          </Field>
        </div>
      </fieldset>

      <details className="group rounded-lg border border-line px-5 py-2" open={Boolean(errors.location || errors.website || errors.brand_colors || errors.creative_style)}>
        <summary className="flex min-h-11 cursor-pointer items-center text-body font-medium text-text">
          Optional: location, website and creative settings <span className="font-normal text-muted">({form.creative_style.replace("_", " ")}, {form.duration_seconds} s, {form.video_format})</span>
        </summary>
      <fieldset className="mt-4 grid grid-cols-1 gap-5 sm:grid-cols-2">
        <Field label="Location (optional)" name="location" error={errors.location}>
          <input {...text("location", { maxLength: 60 })} />
        </Field>
        <Field label="Website (optional)" name="website" error={errors.website} hint="Synthetic demos use .example domains">
          <input {...text("website", { maxLength: 80 })} />
        </Field>
      </fieldset>
      <fieldset className="mt-4 mb-4 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-4">
        <legend className="mb-3 text-sub font-semibold text-text">Creative</legend>
        <Field label="Creative style" name="creative_style" error={errors.creative_style} hint="Discovery picks the producer; nothing is hardcoded">
          <select {...text("creative_style")}>
            <option value="lifestyle">Lifestyle</option>
            <option value="product_showcase">Product showcase</option>
            <option value="bold_typography">Bold typography</option>
          </select>
        </Field>
        <Field label="Duration" name="duration_seconds" error={errors.duration_seconds}>
          <select {...text("duration_seconds")}>
            <option value="15">15 seconds</option>
            <option value="20">20 seconds</option>
            <option value="30">30 seconds</option>
          </select>
        </Field>
        <Field label="Video format" name="video_format" error={errors.video_format}>
          <select {...text("video_format")}>
            <option value="9:16">9:16 portrait</option>
            <option value="16:9">16:9 landscape</option>
          </select>
        </Field>
        <div>
          <span className="mb-1.5 block text-label font-medium text-text" id="brand-colors-label">
            Brand colours (1–4)
          </span>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-labelledby="brand-colors-label">
            {form.brand_colors.map((c, i) => (
              <span key={i} className="flex items-center gap-1">
                <input
                  type="color"
                  aria-label={`Brand colour ${i + 1}`}
                  value={c}
                  onChange={(e) => set("brand_colors", form.brand_colors.map((x, j) => (j === i ? e.target.value.toUpperCase() : x)))}
                  className="h-11 w-12 cursor-pointer rounded-lg border border-line-strong bg-white p-0.5"
                />
                {form.brand_colors.length > 1 && (
                  <button type="button" aria-label={`Remove colour ${i + 1}`} className="rounded-md p-2 text-muted hover:bg-red-50 hover:text-red-700" onClick={() => set("brand_colors", form.brand_colors.filter((_, j) => j !== i))}>
                    <Trash2 className="size-4" aria-hidden />
                  </button>
                )}
              </span>
            ))}
            {form.brand_colors.length < 4 && (
              <button type="button" aria-label="Add brand colour" className="flex size-11 items-center justify-center rounded-lg border border-dashed border-line-strong text-muted hover:text-text" onClick={() => set("brand_colors", [...form.brand_colors, "#1D3557"])}>
                <Plus className="size-4" aria-hidden />
              </button>
            )}
          </div>
          {errors.brand_colors && <p className="mt-1 text-meta text-red-700">{errors.brand_colors}</p>}
        </div>
      </fieldset>
      </details>

      <ErrorNotice error={general} title="The brief was not accepted" />
      <div className="sticky bottom-0 z-10 -mx-6 mt-8 flex flex-wrap items-center justify-end gap-3 border-t border-line bg-panel/95 px-6 py-4 max-sm:-mx-4 max-sm:px-4">
        <p className="mr-auto text-body text-muted">Next: review the locked facts, then start the agents.</p>
        <Button type="submit" variant="primary" busy={busy} icon={<Lock className="size-4" aria-hidden />}>
          Submit brief and lock facts
        </Button>
      </div>
    </form>
  );
}

function FactsReview({ campaign, onBack }: { campaign: Campaign; onBack: () => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const f = campaign.facts.formatted;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      await api.run(campaign.id);
      navigate(`/campaigns/${campaign.id}`);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  const running = error instanceof ApiError && error.status === 409;
  return (
    <Section
      title="Review locked facts"
      description="The backend stored these facts and their SHA-256. ATLAS, the producer and SENTINEL all work from this record."
      actions={<Badge tone="success">{campaign.locked ? "Locked" : "Unlocked"}</Badge>}
    >
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <KeyValue
          items={[
            ["Business", f.business ?? "—"],
            ["Product", f.product ?? "—"],
            ["Location", f.location ?? "—"],
            ["Discount", f.discount ?? "—"],
            ["Price", f.sale_price ? `${f.sale_price} (was ${f.original_price ?? "—"})` : "—"],
            ["Dates", f.dates ?? "—"],
            ["Call to action", f.cta ?? "—"],
            ["Website", f.website ?? "—"],
            ["Format", `${campaign.video_format} · ${campaign.duration_seconds} s · ${campaign.creative_style.replace("_", " ")}`],
            ["Facts SHA-256", <Mono key="sha" title={campaign.facts.sha256}>{shortHash(campaign.facts.sha256, 24)}</Mono>],
          ]}
        />
        <div>
          <p className="mb-2 text-label font-medium text-muted">Approved claims (the only commercial statements allowed on screen)</p>
          <ul className="space-y-2 text-body">
            {campaign.facts.approved_claims.map((c) => (
              <li key={c} className="rounded-md border border-line bg-stone-50 px-3 py-2">
                {c}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="mt-5 space-y-3">
        <ErrorNotice error={error} title={running ? "This campaign is already running" : "Could not start execution"} />
        {running && (
          <Link className="text-body text-brand underline" to={`/campaigns/${campaign.id}`}>
            Open the running campaign
          </Link>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={onBack}>Edit as a new brief</Button>
          <Button variant="primary" busy={busy} onClick={start} icon={<Play className="size-4" aria-hidden />}>
            Start autonomous execution
          </Button>
        </div>
      </div>
    </Section>
  );
}

function RecentCampaigns() {
  const { data, error, loading } = useAsync(() => api.campaigns(), [], { poll: true, intervalMs: 10000 });
  return (
    <Section title="Campaigns" description="Open a campaign to watch it live or replay its decisions.">
      {loading && !data && <Loading />}
      <ErrorNotice error={error} />
      {data && data.length === 0 && <Empty title="No campaigns yet">Submit a brief to create the first one.</Empty>}
      {data && data.length > 0 && (
        <Table caption="Campaigns">
          <thead>
            <tr>
              <th>Campaign</th>
              <th>Status</th>
              <th>Created</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {[...data].reverse().slice(0, 12).map((c) => {
              const s = stageSummary(c.status);
              return (
                <tr key={c.id}>
                  <td>
                    <span className="font-medium">{String(c.facts.canonical.business_name ?? "—")}</span>
                    <span className="text-muted"> · {String(c.facts.canonical.product ?? "")}</span>
                  </td>
                  <td>
                    <Badge tone={s.tone}>{s.label}</Badge>
                  </td>
                  <td className="whitespace-nowrap text-muted">{formatDateTime(c.created_at)}</td>
                  <td className="text-right">
                    <Link className="inline-flex min-h-11 items-center gap-1 whitespace-nowrap px-2 font-medium text-brand hover:underline" to={`/campaigns/${c.id}`}>
                      Open <ArrowRight className="size-4" aria-hidden />
                    </Link>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
    </Section>
  );
}

export default function Studio() {
  const [created, setCreated] = useState<Campaign | null>(null);
  return (
    <>
      <PageHeader
        title="Campaign Studio"
        description="Turn a marketing brief into a verified video advertisement, made by independent AI agents that you can watch and audit."
      />
      <ol className="mb-8 grid grid-cols-1 gap-4 text-body md:grid-cols-3" aria-label="How it works">
        {[
          ["1", "You lock the facts", "Prices, discount, dates and call to action are fixed before any AI runs."],
          ["2", "Agents do the work", "ATLAS plans and discovers a producer; the producer renders a real MP4; SENTINEL checks every fact on screen."],
          ["3", "You decide", "Nothing is released until you approve the exact verified file."],
        ].map(([n, t, d]) => (
          <li key={n} className="flex gap-4 border-l-2 border-brand py-1 pl-4">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-ink text-body font-semibold text-white">{n}</span>
            <span>
              <span className="block text-sub font-semibold text-text">{t}</span>
              <span className="mt-0.5 block text-body text-muted">{d}</span>
            </span>
          </li>
        ))}
      </ol>
      <div className="grid grid-cols-1 gap-8 2xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="space-y-8">
          {created ? (
            <FactsReview campaign={created} onBack={() => setCreated(null)} />
          ) : (
            <Section title="New campaign brief">
              <BriefForm onCreated={setCreated} />
            </Section>
          )}
          <Notice>
            Synthetic businesses only. Everything runs on this machine: the local LLM (Ollama), FFmpeg and Tesseract. Nothing
            is posted or published.
          </Notice>
        </div>
        <RecentCampaigns />
      </div>
    </>
  );
}
