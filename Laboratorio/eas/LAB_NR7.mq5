//+------------------------------------------------------------------+
//| LAB_NR7.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis (Crabel, "NR7"): tras el dia de rango mas estrecho de los ultimos
//| InpDias, el dia siguiente tiende a expandirse; se opera la ruptura del maximo o
//| minimo de ese dia estrecho, dentro del dia y sin pasar la noche.
//|  - Si el rango D1 de ayer es el menor de los ultimos InpDias dias: hoy, entre
//|    InpHoraDesde e InpHoraHasta, el primer cierre M15 por encima del maximo de ayer
//|    compra (por debajo del minimo, vende). Stop al otro lado del rango de ayer (con
//|    minimo de 0,3 ATR diario); objetivo InpObjetivoR x riesgo; cierre a InpCierre.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura tras el dia mas estrecho (NR7) ---"
input int      InpDias          = 7;
input bool     InpFiltroNR      = true;  // false: ruptura del max/min de ayer cualquier dia
input int      InpHoraDesde     = 3;
input int      InpHoraHasta     = 20;
input int      InpCierre        = 22;
input double   InpObjetivoR     = 2.0;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901201;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(hAtrD1 == INVALID_HANDLE || InpDias < 3) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtrD1); }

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

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   MqlDateTime dt; TimeToStruct(t, dt);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(dt.hour >= InpCierre) trade.PositionClose(ticket);
      return;
     }
   if(diaOperado == dt.day_of_year || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta) return;

   MqlRates d[];
   ArraySetAsSeries(d, true);
   if(CopyRates(_Symbol, PERIOD_D1, 1, InpDias, d) < InpDias) return;
   double rAyer = d[0].high - d[0].low;
   if(InpFiltroNR)
   for(int i = 1; i < InpDias; i++)
      if(d[i].high - d[i].low <= rAyer) { diaOperado = dt.day_of_year; return; }   // ayer no fue NR

   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool largo = c1 > d[0].high, corto = c1 < d[0].low;
   if(!largo && !corto) return;
   diaOperado = dt.day_of_year;

   double atr[];
   if(CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double dist = MathMax(ask - d[0].low, 0.3 * atr[0]);
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig),
                InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, dig) : 0, "LAB_NR7");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = MathMax(d[0].high - bid, 0.3 * atr[0]);
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig),
                 InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, dig) : 0, "LAB_NR7");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
