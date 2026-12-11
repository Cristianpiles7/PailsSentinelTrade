//+------------------------------------------------------------------+
//| LAB_RupturaVolumen.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: una ruptura del canal de InpCanal velas (H1) solo es fiable si la vela que
//| rompe lleva volumen (ticks) muy por encima de lo normal; con volumen alto la ruptura
//| continua. Intradia, sin pasar la noche.
//|  - Cierre de la vela H1 cerrada por encima del maximo de las InpCanal anteriores y
//|    volumen de ticks >= InpVolMult x media de las InpCanal anteriores -> compra (simetrico).
//|  - Entrada entre InpHoraDesde e InpHoraHasta; stop InpStopAtr x ATR H1 (14);
//|    objetivo InpObjetivoR x riesgo; cierre forzado a InpCierre. Una operacion al dia.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura con volumen ---"
input int      InpCanal         = 20;
input double   InpVolMult       = 1.8;
input double   InpStopAtr       = 1.0;
input double   InpObjetivoR     = 2.0;
input int      InpHoraDesde     = 9;
input int      InpHoraHasta     = 20;
input int      InpCierre        = 22;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901301;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, 14);
   if(hAtr == INVALID_HANDLE || InpCanal < 5) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); }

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

   MqlRates r[];
   ArraySetAsSeries(r, true);
   int n = InpCanal + 2;
   if(CopyRates(_Symbol, PERIOD_CURRENT, 0, n, r) < n) return;
   double maxC = -DBL_MAX, minC = DBL_MAX, volMedio = 0;
   for(int i = 2; i < n; i++) { maxC = MathMax(maxC, r[i].high); minC = MathMin(minC, r[i].low); volMedio += (double)r[i].tick_volume; }
   volMedio /= InpCanal;
   if(volMedio <= 0 || (double)r[1].tick_volume < InpVolMult * volMedio) return;
   bool largo = r[1].close > maxC, corto = r[1].close < minC;
   if(!largo && !corto) return;

   double atr[];
   if(CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   diaOperado = dt.day_of_year;
   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopAtr * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig),
                InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, dig) : 0, "LAB_RupturaVolumen");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig),
                 InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, dig) : 0, "LAB_RupturaVolumen");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
