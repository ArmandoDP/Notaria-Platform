const {
  Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
  Header, Footer, AlignmentType, BorderStyle, WidthType, ShadingType,
  PageNumberElement, PageBreak, TabStopType, TabStopPosition
} = require('docx');
const fs = require('fs');

const [,, datosPath, outputPath] = process.argv;
const datos = JSON.parse(fs.readFileSync(datosPath, 'utf8'));

const { numero, tramite, fecha, partes, etiquetas, tipo_display } = datos;

const DARK  = '1A1A2E';
const BLUE  = '185FA5';
const GOLD  = 'B8820A';
const GRAY  = 'F7F7F5';
const WHITE = 'FFFFFF';
const RED   = 'E24B4A';
const GREEN = '065F46';
const AMBER = '92400E';
const BORDER_C = 'E5E5E5';

const border  = { style: BorderStyle.SINGLE, size: 1, color: BORDER_C };
const borders = { top: border, bottom: border, left: border, right: border };
const noBorder  = { style: BorderStyle.NONE, size: 0, color: 'FFFFFF' };
const noBorders = { top: noBorder, bottom: noBorder, left: noBorder, right: noBorder };

function getEtiqueta(clave) {
  if (etiquetas[clave]) return etiquetas[clave];
  const parts = clave.split('.');
  return parts[parts.length-1].replace(/_/g,' ').replace(/\b\w/g, c => c.toUpperCase());
}

function getTipoDisplay(tipo) {
  return tipo_display[tipo] || (tipo || 'DOCUMENTO').toUpperCase();
}

function formatValor(valor, clave) {
  if (!valor) return '—';
  if (clave && clave.includes('fecha') && valor.length === 10 && valor.includes('-')) {
    const meses = ['enero','febrero','marzo','abril','mayo','junio','julio','agosto','septiembre','octubre','noviembre','diciembre'];
    const [y,m,d] = valor.split('-').map(Number);
    if (y && m && d) return `${d} de ${meses[m-1]} de ${y}`;
  }
  if (clave && clave.includes('sexo')) {
    return valor.toUpperCase() === 'H' ? 'HOMBRE' : valor.toUpperCase() === 'M' ? 'MUJER' : valor;
  }
  return valor;
}

function space() {
  return new Paragraph({ children: [new TextRun('')] });
}

function pageBreak() {
  return new Paragraph({ children: [new PageBreak()] });
}

function campoRow(etiqueta, valor, critico, confianza) {
  const baja = confianza < 0.8;
  const valorDisplay = !valor ? '—' : baja ? `[ REVISAR — confianza ${(confianza*100).toFixed(0)}% ]` : valor;
  const colorValor   = !valor ? '999999' : baja ? 'B8820A' : critico ? DARK : '333333';
  return new Table({
    width: { size: 9360, type: WidthType.DXA },
    columnWidths: [2800, 6560],
    rows: [new TableRow({ children: [
      new TableCell({
        borders: noBorders,
        width: { size: 2800, type: WidthType.DXA },
        margins: { top: 40, bottom: 40, left: 0, right: 100 },
        children: [new Paragraph({
          spacing: { before: 0, after: 0 },
          children: [new TextRun({ text: etiqueta + ' ...', font: 'Arial', size: 19, color: '888888' })]
        })]
      }),
      new TableCell({
        borders: noBorders,
        width: { size: 6560, type: WidthType.DXA },
        margins: { top: 40, bottom: 40, left: 100, right: 0 },
        children: [new Paragraph({
          spacing: { before: 0, after: 0 },
          children: [new TextRun({ text: valorDisplay, font: 'Arial', size: 19, bold: critico && !baja, color: colorValor })]
        })]
      }),
    ]})]
  });
}

const children = [];

// ── PORTADA ───────────────────────────────────────────────────────────────────
children.push(new Table({
  width: { size: 9360, type: WidthType.DXA },
  columnWidths: [9360],
  rows: [new TableRow({ children: [new TableCell({
    borders: noBorders,
    width: { size: 9360, type: WidthType.DXA },
    shading: { fill: DARK, type: ShadingType.CLEAR },
    margins: { top: 600, bottom: 600, left: 500, right: 500 },
    children: [
      new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 60 },
        children: [new TextRun({ text: 'N3', font: 'Arial', size: 64, bold: true, color: GOLD })] }),
      new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 40 },
        children: [new TextRun({ text: 'NOTARÍA PÚBLICA No. 3', font: 'Arial', size: 28, bold: true, color: WHITE })] }),
      new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 160 },
        children: [new TextRun({ text: 'CELAYA, GUANAJUATO', font: 'Arial', size: 20, color: 'AAAAAA' })] }),
      new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 80 },
        children: [new TextRun({ text: 'SOLICITUD DE TRÁMITE', font: 'Arial', size: 26, bold: true, color: GOLD })] }),
      new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 0 },
        children: [new TextRun({ text: tramite.toUpperCase(), font: 'Arial', size: 20, color: 'CCCCCC' })] }),
    ]
  })] })]}
));

children.push(space());

children.push(new Table({
  width: { size: 9360, type: WidthType.DXA },
  columnWidths: [4680, 4680],
  rows: [new TableRow({ children: [
    new TableCell({ borders, width: { size: 4680, type: WidthType.DXA },
      shading: { fill: GRAY, type: ShadingType.CLEAR },
      margins: { top: 80, bottom: 80, left: 150, right: 150 },
      children: [
        new Paragraph({ spacing: { before: 0, after: 20 }, children: [new TextRun({ text: 'Folio interno', font: 'Arial', size: 17, color: '888888' })] }),
        new Paragraph({ spacing: { before: 0, after: 0 }, children: [new TextRun({ text: numero, font: 'Arial', size: 22, bold: true, color: DARK })] }),
      ] }),
    new TableCell({ borders, width: { size: 4680, type: WidthType.DXA },
      shading: { fill: GRAY, type: ShadingType.CLEAR },
      margins: { top: 80, bottom: 80, left: 150, right: 150 },
      children: [
        new Paragraph({ spacing: { before: 0, after: 20 }, children: [new TextRun({ text: 'Fecha de emisión', font: 'Arial', size: 17, color: '888888' })] }),
        new Paragraph({ spacing: { before: 0, after: 0 }, children: [new TextRun({ text: fecha, font: 'Arial', size: 22, bold: true, color: DARK })] }),
      ] }),
  ]})]
}));

children.push(space());
children.push(new Paragraph({
  spacing: { before: 60, after: 60 },
  children: [new TextRun({ text: 'Este documento contiene la transcripción estructurada de los datos extraídos por Inteligencia Artificial de los documentos de identidad y legales de las partes que intervienen en el trámite.', font: 'Arial', size: 18, italics: true, color: '888888' })]
}));

// ── PARTES ────────────────────────────────────────────────────────────────────
partes.forEach(parte => {
  const docs = parte.docs || [];

  children.push(pageBreak());

  // Encabezado de la parte
  const rolDisplay    = (parte.rol || 'PARTE').toUpperCase().replace(/_/g,' ');
  const nombreDisplay = (parte.nombre_completo || 'Sin nombre').toUpperCase();

  children.push(new Table({
    width: { size: 9360, type: WidthType.DXA },
    columnWidths: [9360],
    rows: [new TableRow({ children: [new TableCell({
      borders: noBorders,
      width: { size: 9360, type: WidthType.DXA },
      shading: { fill: DARK, type: ShadingType.CLEAR },
      margins: { top: 200, bottom: 200, left: 300, right: 300 },
      children: [
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 60 },
          children: [new TextRun({ text: rolDisplay, font: 'Arial', size: 22, bold: true, color: GOLD })] }),
        new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 0 },
          children: [new TextRun({ text: nombreDisplay, font: 'Arial', size: 26, bold: true, color: WHITE })] }),
      ]
    })] })]
  }));

  children.push(space());

  if (docs.length === 0) {
    children.push(new Paragraph({
      spacing: { before: 80, after: 80 },
      children: [new TextRun({ text: '[ SIN DOCUMENTOS CARGADOS ]', font: 'Arial', size: 20, bold: true, color: '999999', italics: true })]
    }));
  }

  docs.forEach(doc => {
    const campos    = doc.campos || {};
    const tipoDoc   = doc.tipo_doc || 'default';
    const vigente   = doc.vigente !== false;
    const estadoIa  = doc.estado_ia || '';
    const mensajeIa = doc.mensaje_ia || '';
    const nombreDoc = doc.nombre_config || getTipoDisplay(tipoDoc);

    // Header documento
    children.push(new Paragraph({
      spacing: { before: 160, after: 80 },
      border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: BLUE, space: 1 } },
      children: [new TextRun({ text: nombreDoc.toUpperCase(), font: 'Arial', size: 22, bold: true, color: DARK })]
    }));

    // Alerta vencido
    if (!vigente) {
      children.push(new Paragraph({
        spacing: { before: 60, after: 60 },
        children: [new TextRun({ text: '⚠ DOCUMENTO VENCIDO — ' + mensajeIa, font: 'Arial', size: 19, bold: true, color: RED })]
      }));
    }

    const camposValidos = Object.entries(campos).filter(([, v]) => v.valor);

    if (camposValidos.length === 0) {
      children.push(new Paragraph({
        spacing: { before: 60, after: 60 },
        children: [new TextRun({ text: '[ PENDIENTE DE CARGA O SIN DATOS EXTRAÍDOS ]', font: 'Arial', size: 19, italics: true, color: '999999' })]
      }));
    } else {
      camposValidos.forEach(([clave, campo]) => {
        const etiqueta  = getEtiqueta(clave);
        const valor     = formatValor(campo.valor, clave);
        const critico   = campo.critico || false;
        const confianza = campo.confianza || 0;
        children.push(campoRow(etiqueta, valor, critico, confianza));
      });
    }

    // Campos críticos faltantes
    const faltantes = Object.entries(campos).filter(([, v]) => !v.valor && v.critico);
    if (faltantes.length > 0) {
      children.push(space());
      children.push(new Paragraph({
        spacing: { before: 40, after: 20 },
        children: [new TextRun({ text: 'Campos críticos no encontrados:', font: 'Arial', size: 18, bold: true, color: RED })]
      }));
      faltantes.forEach(([clave]) => {
        children.push(new Paragraph({
          spacing: { before: 20, after: 20 },
          children: [new TextRun({ text: '  • ' + getEtiqueta(clave), font: 'Arial', size: 18, color: RED })]
        }));
      });
    }

    children.push(space());
  });

  // Control de integridad
  const validados  = docs.filter(d => d.estado_ia === 'validado').length;
  const revision   = docs.filter(d => d.estado_ia === 'revision_requerida').length;
  const rechazados = docs.filter(d => d.estado_ia === 'rechazado').length;
  const totalCampos = docs.reduce((acc, d) => acc + Object.keys(d.campos || {}).length, 0);
  const bajaCamp   = docs.reduce((acc, d) => acc + Object.values(d.campos || {}).filter(v => v.confianza < 0.8 && v.valor).length, 0);
  const estatusParte = rechazados > 0 ? 'INCOMPLETA' : revision > 0 ? 'EN REVISIÓN' : validados === docs.length && docs.length > 0 ? 'COMPLETA' : 'EN PROCESO';
  const colorEstatus = rechazados > 0 ? RED : revision > 0 ? AMBER : validados === docs.length && docs.length > 0 ? GREEN : BLUE;

  children.push(new Table({
    width: { size: 9360, type: WidthType.DXA },
    columnWidths: [9360],
    rows: [new TableRow({ children: [new TableCell({
      borders,
      width: { size: 9360, type: WidthType.DXA },
      shading: { fill: GRAY, type: ShadingType.CLEAR },
      margins: { top: 160, bottom: 160, left: 300, right: 300 },
      children: [
        new Paragraph({ spacing: { before: 0, after: 60 }, children: [new TextRun({ text: '── CONTROL DE INTEGRIDAD ──────────────────────────────', font: 'Courier New', size: 18, color: '888888' })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `Documentos cargados:        ${docs.length}`, font: 'Courier New', size: 18, color: DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `Documentos validados:       ${validados}`, font: 'Courier New', size: 18, color: validados === docs.length && docs.length > 0 ? GREEN : DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `En revisión:                ${revision}`, font: 'Courier New', size: 18, color: revision > 0 ? AMBER : DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `Rechazados:                 ${rechazados}`, font: 'Courier New', size: 18, color: rechazados > 0 ? RED : DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `Campos extraídos:           ${totalCampos}`, font: 'Courier New', size: 18, color: DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 30 }, children: [new TextRun({ text: `Campos confianza baja:      ${bajaCamp}`, font: 'Courier New', size: 18, color: bajaCamp > 0 ? AMBER : DARK })] }),
        new Paragraph({ spacing: { before: 0, after: 0 }, children: [new TextRun({ text: `Estatus de la parte:        ${estatusParte}`, font: 'Courier New', size: 18, bold: true, color: colorEstatus })] }),
      ]
    })] })]
  }));
});

// ── GENERAR ───────────────────────────────────────────────────────────────────
const doc = new Document({
  styles: { default: { document: { run: { font: 'Arial', size: 20 } } } },
  sections: [{
    properties: {
      page: {
        size: { width: 12240, height: 15840 },
        margin: { top: 1440, right: 1440, bottom: 1440, left: 1440 }
      }
    },
    headers: {
      default: new Header({
        children: [new Paragraph({
          border: { bottom: { style: BorderStyle.SINGLE, size: 4, color: GOLD, space: 1 } },
          spacing: { before: 0, after: 120 },
          tabStops: [{ type: TabStopType.RIGHT, position: TabStopPosition.MAX }],
          children: [
            new TextRun({ text: 'Notaría Pública No. 3 — Solicitud de Trámite', font: 'Arial', size: 18, color: '888888' }),
            new TextRun({ text: '\t' }),
            new TextRun({ text: numero, font: 'Arial', size: 18, color: 'AAAAAA' }),
          ]
        })]
      })
    },
    footers: {
      default: new Footer({
        children: [new Paragraph({
          border: { top: { style: BorderStyle.SINGLE, size: 4, color: GOLD, space: 1 } },
          spacing: { before: 120, after: 0 },
          tabStops: [{ type: TabStopType.RIGHT, position: TabStopPosition.MAX }],
          children: [
            new TextRun({ text: 'Notaría Pública No. 3 · Celaya, Gto. · Generado por N3 AI', font: 'Arial', size: 17, color: 'AAAAAA' }),
            new TextRun({ text: '\t' }),
            new TextRun({ text: 'Página ', font: 'Arial', size: 17, color: '888888' }),
            new TextRun({ children: [new PageNumberElement()], font: 'Arial', size: 17 }),
          ]
        })]
      })
    },
    children,
  }]
});

Packer.toBuffer(doc).then(buffer => {
  fs.writeFileSync(outputPath, buffer);
  console.log('OK');
}).catch(err => {
  console.error(err.message);
  process.exit(1);
});