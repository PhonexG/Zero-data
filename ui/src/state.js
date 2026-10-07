export const state = {
  exportFormat: "csv",
  databaseType: "relational",
  tables: [],
  activeTableId: null
};

export function addTable(name = null, rowsCount = 100) {
  const table = {
    id: `tbl_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
    name: name || `table_${state.tables.length + 1}`,
    rows_count: rowsCount,
    fields: []
  };
  state.tables.push(table);
  state.activeTableId = table.id;
  return table;
}

export function deleteTable(tableId) {
  if (state.tables.length <= 1) {
    throw new Error("Повинна залишитися хоча б одна таблиця!");
  }
  state.tables = state.tables.filter(t => t.id !== tableId);
  if (state.activeTableId === tableId) {
    state.activeTableId = state.tables[0].id;
  }
}

export function addFieldToTable(tableId, initialData = null) {
  const table = state.tables.find(t => t.id === tableId);
  if (!table) return null;

  const field = initialData ? { ...initialData } : {
    id: `fld_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
    name: "",
    type: "string",
    generator: "random_name_dict",
    primary_key: false,
    params: {},
    edge_cases: null
  };

  if (!field.id) {
    field.id = `fld_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`;
  }

  table.fields.push(field);
  return field;
}

export function removeFieldFromTable(tableId, fieldId) {
  const table = state.tables.find(t => t.id === tableId);
  if (table) {
    table.fields = table.fields.filter(f => f.id !== fieldId);
  }
}

export function getActiveTable() {
  return state.tables.find(t => t.id === state.activeTableId) || null;
}

export function loadSchemaFromTemplate(config) {
  const fmt = (config.export_format || config.format || config.target_type || "csv").toLowerCase();
  state.exportFormat = (fmt === "nosql" || fmt === "mongodb" || fmt === "json") ? "json" : (fmt === "sql" || fmt === "postgres") ? "sql" : "csv";
  state.databaseType = config.database_type || (state.exportFormat === "json" ? "document" : "relational");

  const tables = config.tables && config.tables.length > 0
    ? config.tables
    : (config.fields ? [{ name: config.table_name || "data", rows_count: config.rows_count || 1000, fields: config.fields }] : []);

  state.tables = tables.map(t => ({
    id: `tbl_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
    name: t.name,
    rows_count: t.rows_count || 100,
    fields: (t.fields || []).map(f => ({
      id: `fld_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
      name: f.name,
      type: f.type || "string",
      generator: f.generator || "random_name_dict",
      primary_key: Boolean(f.primary_key),
      params: f.params ? JSON.parse(JSON.stringify(f.params)) : {},
      edge_cases: f.edge_cases ? JSON.parse(JSON.stringify(f.edge_cases)) : null
    }))
  }));

  if (state.tables.length > 0) {
    state.activeTableId = state.tables[0].id;
  }
}

export function validateStateBeforeGeneration() {
  if (state.tables.length === 0) return "Створіть хоча б одну таблицю!";
  for (const t of state.tables) {
    if (!t.fields || t.fields.length === 0) {
      return `Таблиця "${t.name}" не містить жодної колонки!`;
    }
    for (const f of t.fields) {
      if (!f.name || !f.name.trim()) {
        return `У таблиці "${t.name}" є поле без назви. Заповніть усі назви.`;
      }
    }
  }
  return null;
}

export function exportPayload() {
  return {
    export_format: state.exportFormat,
    database_type: state.databaseType,
    tables: state.tables.map(t => ({
      name: t.name,
      rows_count: parseInt(t.rows_count, 10) || 10,
      fields: t.fields.map(f => {
        const fieldObj = {
          name: f.name,
          type: f.type,
          generator: f.generator
        };
        if (f.primary_key) fieldObj.primary_key = true;

        // Очищаємо параметри від будь-яких порожніх рядків та сміття перед відправкою на бекенд
        if (f.params && Object.keys(f.params).length > 0) {
          const cleanedParams = {};
          Object.entries(f.params).forEach(([key, val]) => {
            if (val !== "" && val !== null && val !== undefined && !Number.isNaN(val)) {
              cleanedParams[key] = val;
            }
          });

          if (Object.keys(cleanedParams).length > 0) {
            fieldObj.params = cleanedParams;
          }
        }

        if (f.edge_cases) fieldObj.edge_cases = f.edge_cases;
        return fieldObj;
      })
    }))
  };
}