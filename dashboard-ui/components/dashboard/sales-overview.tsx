"use client";

import { FormEvent, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type {
  CreateSaleProductPayload,
  RecordCameraSalePayload,
  SalesReport,
} from "@/hooks/use-cafe-dashboard";
import { useI18n } from "@/lib/i18n";
import { formatDateTime, formatNumber } from "@/lib/format";
import { HugeiconsIcon } from "@hugeicons/react";
import {
  ArtificialIntelligence01Icon,
  ShoppingBag01Icon,
} from "@hugeicons/core-free-icons";

interface SalesOverviewProps {
  sales: SalesReport | null;
  loading: boolean;
  onCreateProduct: (payload: CreateSaleProductPayload) => Promise<void>;
  onRecordSale: (payload: RecordCameraSalePayload) => Promise<void>;
  onFilter: (question: string, language: "ar" | "fr") => Promise<string[]>;
}

function parseAmount(value: string): number | null {
  if (!/^\d+(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  return Number.isSafeInteger(cents) ? cents : null;
}

function formatAmount(amountCents: number, locale: string): string {
  return formatNumber(amountCents / 100, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function SalesOverview({
  sales,
  loading,
  onCreateProduct,
  onRecordSale,
  onFilter,
}: SalesOverviewProps) {
  const { locale, t } = useI18n();
  const [productName, setProductName] = useState("");
  const [category, setCategory] = useState("");
  const [unitPrice, setUnitPrice] = useState("");
  const [selectedProductId, setSelectedProductId] = useState("");
  const [cameraId, setCameraId] = useState<"camera-1" | "camera-2">(
    "camera-1",
  );
  const [quantity, setQuantity] = useState("1");
  const [query, setQuery] = useState("");
  const [aiQuestion, setAiQuestion] = useState("");
  const [aiMatches, setAiMatches] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const filteredProducts = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    const matches = aiMatches === null ? null : new Set(aiMatches);
    return (sales?.products ?? []).filter((product) => {
      if (matches && !matches.has(product.product_id)) return false;
      if (!normalizedQuery) return true;
      return [product.name, product.category].some((value) =>
        value.toLowerCase().includes(normalizedQuery),
      );
    });
  }, [aiMatches, query, sales?.products]);

  const maxUnits = Math.max(
    1,
    ...(sales?.products ?? []).map((product) => product.units_sold),
  );

  const createProduct = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const priceCents = parseAmount(unitPrice);
    if (!productName.trim() || !category.trim() || priceCents === null) {
      setError(t("invalidProductData"));
      return;
    }
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      await onCreateProduct({
        name: productName.trim(),
        category: category.trim(),
        unit_price_cents: priceCents,
      });
      setProductName("");
      setCategory("");
      setUnitPrice("");
      setMessage(t("productCreated"));
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("invalidProductData"),
      );
    } finally {
      setBusy(false);
    }
  };

  const registerSale = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsedQuantity = Number(quantity);
    if (
      !selectedProductId ||
      !Number.isSafeInteger(parsedQuantity) ||
      parsedQuantity <= 0
    ) {
      setError(t("invalidSaleData"));
      return;
    }
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      await onRecordSale({
        product_id: selectedProductId,
        camera_id: cameraId,
        quantity: parsedQuantity,
      });
      setQuantity("1");
      setMessage(t("saleRegistered"));
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("invalidSaleData"),
      );
    } finally {
      setBusy(false);
    }
  };

  const filterWithAi = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const question = aiQuestion.trim();
    if (!question) return;
    setAiBusy(true);
    setError(null);
    try {
      setAiMatches(await onFilter(question, locale));
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("salesFilterError"),
      );
    } finally {
      setAiBusy(false);
    }
  };

  const cards = [
    {
      label: t("totalUnitsSold"),
      value: sales ? formatNumber(sales.total_units, locale) : "—",
    },
    {
      label: t("topProduct"),
      value: sales?.top_product?.name ?? "—",
    },
    {
      label: t("productsTracked"),
      value: sales ? formatNumber(sales.product_count, locale) : "—",
    },
    {
      label: t("activeCameras"),
      value: sales ? formatNumber(sales.camera_count, locale) : "—",
    },
  ];

  return (
    <section id="sales" className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold">{t("salesAnalytics")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("salesDescription")}
          </p>
        </div>
        <span className="inline-flex w-fit items-center gap-2 rounded-full border bg-card px-3 py-1.5 text-xs font-medium text-muted-foreground">
          <span aria-hidden="true" className="size-2 rounded-full bg-success" />
          {t("cameraSalesOnly")}
        </span>
      </div>

      {error && (
        <p
          className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          role="alert"
        >
          {error}
        </p>
      )}
      {message && (
        <p
          className="rounded-lg border border-success/30 bg-success/5 px-4 py-3 text-sm text-success"
          role="status"
        >
          {message}
        </p>
      )}

      <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((card) => (
          <div
            key={card.label}
            className="rounded-xl border bg-card p-4 shadow-sm"
          >
            <dt className="text-sm text-muted-foreground">{card.label}</dt>
            <dd className="mt-3 break-words text-2xl font-semibold tabular-nums">
              {loading ? "…" : card.value}
            </dd>
          </div>
        ))}
      </dl>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="rounded-xl border bg-card p-4">
          <div className="flex items-center gap-3">
            <span className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <HugeiconsIcon icon={ShoppingBag01Icon} className="size-4" />
            </span>
            <div>
              <h3 className="font-medium">{t("topProduct")}</h3>
              <p className="text-sm text-muted-foreground">
                {t("salesDescription")}
              </p>
            </div>
          </div>
          <div className="mt-5 space-y-4">
            {(sales?.products ?? []).filter((product) => product.units_sold > 0).slice(0, 5).map(
              (product, index) => (
                <div key={product.product_id}>
                  <div className="mb-2 flex items-center justify-between gap-3 text-sm">
                    <span className="min-w-0 truncate font-medium">
                      {formatNumber(index + 1, locale)}. {product.name}
                    </span>
                    <span className="shrink-0 tabular-nums text-muted-foreground">
                      {formatNumber(product.units_sold, locale)} {t("unitsSold")}
                    </span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full bg-primary"
                      style={{
                        width: `${(product.units_sold / maxUnits) * 100}%`,
                      }}
                    />
                  </div>
                </div>
              ),
            )}
            {sales && sales.total_units === 0 && (
              <p className="py-4 text-sm text-muted-foreground">{t("noSales")}</p>
            )}
          </div>
        </div>

        <form
          onSubmit={filterWithAi}
          className="rounded-xl border bg-card p-4"
        >
          <div className="flex items-center gap-3">
            <span className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <HugeiconsIcon
                icon={ArtificialIntelligence01Icon}
                className="size-4"
              />
            </span>
            <div>
              <h3 className="font-medium">{t("aiProductFilter")}</h3>
              <p className="text-xs text-muted-foreground">
                {t("aiProductFilterDescription")}
              </p>
            </div>
          </div>
          <Input
            value={aiQuestion}
            onChange={(event) => setAiQuestion(event.target.value)}
            placeholder={t("filterProductsPlaceholder")}
            className="mt-4"
            disabled={aiBusy}
          />
          <div className="mt-3 flex gap-2">
            <Button type="submit" size="sm" disabled={aiBusy || !aiQuestion.trim()}>
              {aiBusy ? t("thinking") : t("filter")}
            </Button>
            {aiMatches !== null && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setAiMatches(null)}
              >
                {t("clearFilter")}
              </Button>
            )}
          </div>
        </form>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <form onSubmit={createProduct} className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("addProduct")}</h3>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <label className="grid gap-1 text-sm">
              {t("productName")}
              <Input
                value={productName}
                onChange={(event) => setProductName(event.target.value)}
                required
              />
            </label>
            <label className="grid gap-1 text-sm">
              {t("category")}
              <Input
                value={category}
                onChange={(event) => setCategory(event.target.value)}
                required
              />
            </label>
            <label className="grid gap-1 text-sm sm:col-span-2">
              {t("unitPrice")}
              <Input
                type="number"
                min="0"
                step="0.01"
                inputMode="decimal"
                value={unitPrice}
                onChange={(event) => setUnitPrice(event.target.value)}
                required
              />
            </label>
          </div>
          <Button type="submit" className="mt-4" disabled={busy}>
            {t("createProduct")}
          </Button>
        </form>

        <form onSubmit={registerSale} className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("registerSale")}</h3>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <label className="grid gap-1 text-sm">
              {t("selectProduct")}
              <select
                value={selectedProductId}
                onChange={(event) => setSelectedProductId(event.target.value)}
                className="h-9 rounded-md border bg-background px-3"
                required
              >
                <option value="" disabled>
                  {t("selectProduct")}
                </option>
                {(sales?.products ?? []).map((product) => (
                  <option key={product.product_id} value={product.product_id}>
                    {product.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-1 text-sm">
              {t("camera")}
              <select
                value={cameraId}
                onChange={(event) =>
                  setCameraId(event.target.value as "camera-1" | "camera-2")
                }
                className="h-9 rounded-md border bg-background px-3"
              >
                <option value="camera-1">{t("camera1")}</option>
                <option value="camera-2">{t("camera2")}</option>
              </select>
            </label>
            <label className="grid gap-1 text-sm sm:col-span-2">
              {t("quantity")}
              <Input
                type="number"
                min="1"
                step="1"
                value={quantity}
                onChange={(event) => setQuantity(event.target.value)}
                required
              />
            </label>
          </div>
          <Button type="submit" className="mt-4" disabled={busy}>
            {t("registerSaleButton")}
          </Button>
        </form>
      </div>

      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="flex flex-col gap-3 border-b p-4 sm:flex-row sm:items-center sm:justify-between">
          <h3 className="font-medium">{t("productsTracked")}</h3>
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("filterProductsPlaceholder")}
            className="w-full sm:w-64"
          />
        </div>
        <div className="divide-y">
          {filteredProducts.map((product) => (
            <article
              key={product.product_id}
              className="grid gap-3 px-4 py-4 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto]"
            >
              <div className="min-w-0">
                <h4 className="truncate font-medium">{product.name}</h4>
                <p className="mt-1 text-sm text-muted-foreground">
                  {product.category}
                </p>
              </div>
              <p className="text-sm">
                <span className="text-muted-foreground">{t("unitsSold")}: </span>
                <span className="font-medium tabular-nums">
                  {formatNumber(product.units_sold, locale)}
                </span>
              </p>
              <p className="text-sm">
                <span className="text-muted-foreground">{t("revenue")}: </span>
                <span className="font-medium tabular-nums">
                  {formatAmount(product.revenue_cents, locale)}
                </span>
              </p>
              <p className="text-sm">
                <span className="text-muted-foreground">{t("lastSale")}: </span>
                <span className="font-medium">
                  {product.last_sold_at
                    ? formatDateTime(product.last_sold_at, locale)
                    : "—"}
                </span>
              </p>
            </article>
          ))}
          {!filteredProducts.length && (
            <p className="px-4 py-8 text-center text-sm text-muted-foreground">
              {sales?.product_count
                ? t("noMatchingProducts")
                : t("noSales")}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
