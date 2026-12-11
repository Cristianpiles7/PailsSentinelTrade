//+------------------------------------------------------------------+
//| LAB_DiaTendencia.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en un "dia de tendencia" (a media tarde el precio esta en el extremo del
//| rango del dia y ese rango ya es amplio) el movimiento sigue hasta el cierre.
//|  - A las InpHora (servidor), con el rango del dia >= InpRangoMinAtr x ATR D1:
//|    si el cierre de la vela esta en el InpExtremo superior del rango -> compra;
//|    en el inferior -> vende. Salida a InpSalida (hh*100+mm). Stop InpStopAtr x ATR D1.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: dia de tendencia ---"
input int      InpHora          = 18;
input double   InpExtremo       = 0.15;   // fraccion del rango del dia que cuenta como extremo
input double   InpRangoMinAtr   = 0.8;
input double   InpStopAtr       = 0.4;
input int      InpSalida        = 2245;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901701;

CTrade   trade;
int      hAtrD1;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   return hAtrD1 == INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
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
   int hm = dt.hour * 100 + dt.min;

   ulong ticket = MiPosicion();
   if(ticket > 0) { if(hm >= InpSalida) trade.PositionClose(ticket); return; }
   if(dt.hour != InpHora || diaOperado == dt.day_of_year) return;
   diaOperado = dt.day_of_year;

   double hi = iHigh(_Symbol, PERIOD_D1, 0), lo = iLow(_Symbol, PERIOD_D1, 0);
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   double atr[];
   if(CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   double rango = hi - lo;
   if(rango < InpRangoMinAtr * atr[0]) return;
   double pos = (c1 - lo) / rango;
   bool largo = pos >= 1.0 - InpExtremo, corto = pos <= InpExtremo;
   if(!largo && !corto) return;

   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_DiaTendencia");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_DiaTendencia");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
