//+------------------------------------------------------------------+
//| LAB_FuerzaRelativa.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: una accion que en la primera parte de la sesion de Nueva York va mucho
//| mas fuerte (o mas debil) que su indice sigue haciendolo el resto del dia
//| (InpModo = 1), o lo devuelve (InpModo = -1).
//|  - A la hora de decision (InpHoraDecision:InpMinDecision, servidor) mide el movimiento
//|    desde la apertura (16:30 servidor) de la accion y del indice, cada uno en ATR(14)
//|    diarios propios: rel = mov_accion/ATR_accion - mov_indice/ATR_indice.
//|  - Si |rel| >= InpUmbral: entra en la direccion InpModo * signo(rel).
//|  - Stop InpStopAtr x ATR diario; objetivo InpObjetivoR x riesgo; cierre 22:45.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: fuerza relativa frente al indice (hora de servidor) ---"
input string   InpIndice        = "US500.cash";
input int      InpModo          = 1;     // 1 = continua, -1 = revierte
input int      InpHoraApertura  = 16;
input int      InpMinApertura   = 30;
input int      InpHoraDecision  = 18;
input int      InpMinDecision   = 0;
input double   InpUmbral        = 0.5;   // diferencia minima en ATR diarios
input double   InpStopAtr       = 0.5;
input double   InpObjetivoR     = 1.5;   // 0 = sin objetivo
input int      InpCierreHora    = 22;
input int      InpCierreMin     = 45;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900801;

CTrade   trade;
int      hAtr, hAtrIdx;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   if(!SymbolSelect(InpIndice, true)) return INIT_FAILED;
   hAtr = iATR(_Symbol, PERIOD_D1, 14);
   hAtrIdx = iATR(InpIndice, PERIOD_D1, 14);
   if(hAtr == INVALID_HANDLE || hAtrIdx == INVALID_HANDLE || (InpModo != 1 && InpModo != -1)) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); IndicatorRelease(hAtrIdx); }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

// Apertura de la sesion de hoy y ultimo cierre antes de "hasta" (M5 del simbolo dado)
bool Movimiento(const string sim, const datetime desde, const datetime hasta, double &mov)
  {
   MqlRates r[];
   int n = CopyRates(sim, PERIOD_M5, desde, hasta - 1, r);
   if(n < 3) return false;
   mov = r[n - 1].close - r[0].open;
   return true;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   MqlDateTime dt;
   TimeToStruct(t, dt);
   int minutoDia = dt.hour * 60 + dt.min;

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(minutoDia >= InpCierreHora * 60 + InpCierreMin) trade.PositionClose(ticket);
      return;
     }
   if(diaOperado == dt.day_of_year || minutoDia != InpHoraDecision * 60 + InpMinDecision) return;
   diaOperado = dt.day_of_year;

   datetime hoy = t - (dt.hour * 3600 + dt.min * 60 + dt.sec);
   datetime ini = hoy + InpHoraApertura * 3600 + InpMinApertura * 60;
   double movA, movI, a[], ai[];
   if(!Movimiento(_Symbol, ini, t, movA) || !Movimiento(InpIndice, ini, t, movI)) return;
   if(CopyBuffer(hAtr, 0, 1, 1, a) < 1 || CopyBuffer(hAtrIdx, 0, 1, 1, ai) < 1 || a[0] <= 0 || ai[0] <= 0) return;
   double rel = movA / a[0] - movI / ai[0];
   if(MathAbs(rel) < InpUmbral) return;
   int dir = InpModo * (rel > 0 ? 1 : -1);

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * a[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(dir > 0)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig),
                InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, dig) : 0, "LAB_FuerzaRelativa");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig),
                 InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, dig) : 0, "LAB_FuerzaRelativa");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
