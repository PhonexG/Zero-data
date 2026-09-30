
export const GENERATORS = {
  unique_id: {
    label: "Unique ID (UUID)",
    inferredType: "uuid",
    isPkCapable: true,
    params: []
  },
  random_name_dict: {
    label: "Випадкові імена (String)",
    inferredType: "string",
    params: []
  },
  normal_distribution: {
    label: "Нормальний розподіл (Normal)",
    inferredType: "integer",
    hasEdgeCases: true,
    params: [
      { key: "mean", label: "Mean (μ)", type: "number", default: 0 },
      { key: "std_dev", label: "Std Dev (σ)", type: "number", default: 1 },
      { key: "min", label: "Min (опц.)", type: "number", default: "" },
      { key: "max", label: "Max (опц.)", type: "number", default: "" }
    ]
  },
  lognormal_distribution: {
    label: "Логнормальний розподіл (Lognormal)",
    inferredType: "decimal",
    hasEdgeCases: true,
    params: [
      { key: "mean", label: "Mean (μ)", type: "number", default: 0 },
      { key: "std_dev", label: "Std Dev (σ)", type: "number", default: 1 },
      { key: "precision", label: "Precision", type: "number", default: 2 },
      { key: "min", label: "Min (опц.)", type: "number", default: "" }
    ]
  },
  uniform_distribution: {
    label: "Рівномірний розподіл (Uniform)",
    inferredType: "decimal",
    hasEdgeCases: true,
    params: [
      { key: "min", label: "Min", type: "number", default: 0 },
      { key: "max", label: "Max", type: "number", default: 100 }
    ]
  },
  exponential_distribution: {
    label: "Експоненційний розподіл",
    inferredType: "decimal",
    hasEdgeCases: true,
    params: [
      { key: "lam", label: "Lambda (λ)", type: "number", default: 1.0 }
    ]
  },
  poisson_distribution: {
    label: "Розподіл Пуассона",
    inferredType: "integer",
    hasEdgeCases: true,
    params: [
      { key: "lam", label: "Lambda (λ)", type: "number", default: 5 }
    ]
  },
  beta_distribution: {
    label: "Бета-розподіл",
    inferredType: "decimal",
    hasEdgeCases: true,
    params: [
      { key: "alpha", label: "Alpha (α)", type: "number", default: 2.0 },
      { key: "beta", label: "Beta (β)", type: "number", default: 5.0 }
    ]
  },
  weighted_choice: {
    label: "Зважений вибір (Weighted Choice)",
    inferredType: "string",
    isCustomWeighted: true,
    params: []
  },
  foreign_key: {
    label: "Зовнішній ключ (Foreign Key)",
    inferredType: "uuid",
    isForeignKey: true,
    params: []
  }
};