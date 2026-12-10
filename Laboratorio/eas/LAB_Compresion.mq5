//+------------------------------------------------------------------+
//| LAB_Compresion.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: tras una compresion de volatilidad (ancho de Bollinger en minimos de las
//| ultimas InpVentana velas) viene una expansion; se opera la ruptura de esa compresion
//| a favor, dentro del dia y sin pasar la noche (sin swap).
//|  - Compresion: ancho(BB InpBbPeriodo, InpBbDesv) de la vela cerrada <= minimo de las
//|    InpVentana anteriores (con margen InpMargen). Se "arma" durante InpArmadoVelas velas.
//|  - Armado, el primer cierre fuera de las bandas entre InpHoraDesde e InpHoraHasta
//|    abre a favor. Stop en la banda contraria (con tope minimo de 0,3 ATR diario);
//|    objetivo InpObjetivoR x riesgo; cierre forzado a InpCierre.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura tras compresion de volatilidad ---"
input int      InpBbPeriodo     = 20;
input double   InpBbDesv        = 2.0;
input int      InpVentana       = 100;   // velas para buscar el minimo de ancho
input double   InpMargen        = 1.05;  // compresion si ancho <= minimo previo x margen
input int      InpArmadoVelas   = 6;     // velas que dura armada la compresion
input int      InpHoraDesde     = 9;     // hora de servidor desde la que se puede entrar
input int      InpHoraHasta     = 19;    // y hasta la que (excluida)
input int      InpCierre        = 22;    // cierre forzado
input double   InpObjetivoR     = 2.0;
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 901101;

CTrade   trade;
int      hBb, hAtrD1;
datetime ultimaVela = 0;
int      armada = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hBb = iBands(_Symbol, PERIOD_CURRENT, InpBbPeriodo, 0, InpBbDesv, PRICE_CLOSE);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(hBb == INVALID_HANDLE || hAtrD1 == INVALID_HANDLE || InpVentana < 10) return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hBb); IndicatorRelease(hAtrD1); }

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

   int n = InpVentana + 2;
   double sup[], inf[];
   ArraySetAsSeries(sup, true); ArraySetAsSeries(inf, true);
   if(CopyBuffer(hBb, 1, 0, n, sup) < n || CopyBuffer(hBb, 2, 0, n, inf) < n) return;
   double anchoAhora = sup[1] - inf[1];
   double minPrevio = DBL_MAX;
   for(int i = 2; i < n; i++) minPrevio = MathMin(minPrevio, sup[i] - inf[i]);
   if(anchoAhora <= minPrevio * InpMargen) armada = InpArmadoVelas;
   else if(armada > 0) armada--;

   if(armada <= 0 || dt.hour < InpHoraDesde || dt.hour >= InpHoraHasta) return;
   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool largo = c1 > sup[1], corto = c1 < inf[1];
   if(!largo && !corto) return;
   armada = 0;

   double atr[];
   if(CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double dist = MathMax(ask - inf[1], 0.3 * atr[0]);
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig),
                InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, dig) : 0, "LAB_Compresion");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = MathMax(sup[1] - bid, 0.3 * atr[0]);
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig),
                 InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, dig) : 0, "LAB_Compresion");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
