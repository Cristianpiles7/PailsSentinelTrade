//+------------------------------------------------------------------+
//| LAB_RupturaSesion.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: el rango de la sesion asiatica concentra ordenes a ambos lados; la
//| ruptura de ese rango en la apertura de Londres arrastra el precio el resto del dia.
//| Rango de InpRangoDesde a InpRangoHasta (hora de SERVIDOR FTMO, GMT+2/+3: 10:00 de
//| servidor = 08:00 de Londres todo el año). Entra con el primer cierre de vela fuera del
//| rango hasta InpUltimaEntrada; stop al otro lado del rango (con tope en ATR); objetivo
//| a InpObjetivoR veces el riesgo; cierra todo a InpCierre. Una operacion al dia como
//| mucho. Nunca pasa la noche: sin swap.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura del rango asiatico (hora de servidor) ---"
input int      InpRangoDesde    = 2;     // inicio del rango (incluida)
input int      InpRangoHasta    = 10;    // fin del rango (excluida) = apertura de Londres
input int      InpUltimaEntrada = 14;    // no entra a partir de esta hora
input int      InpCierre        = 22;    // cierra lo abierto a esta hora
input double   InpObjetivoR     = 1.5;   // objetivo en multiplos del riesgo (0 = sin objetivo)
input double   InpRangoMinAtr   = 0.3;   // rango minimo en ATR diario (si no, no opera)
input double   InpRangoMaxAtr   = 1.2;   // rango maximo en ATR diario (si no, no opera)
input int      InpEmaTendencia  = 0;     // 0 = sin filtro; N = solo a favor del cierre D1 de ayer frente a su EMA(N) diaria
input group    "--- Riesgo ---"
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900501;

CTrade   trade;
int      hAtrD1;
int      hEmaD1 = INVALID_HANDLE;
datetime ultimaVela = 0;
int      diaOperado = -1;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtrD1 = iATR(_Symbol, PERIOD_D1, 14);
   if(InpEmaTendencia > 0) hEmaD1 = iMA(_Symbol, PERIOD_D1, InpEmaTendencia, 0, MODE_EMA, PRICE_CLOSE);
   if(hAtrD1 == INVALID_HANDLE || InpRangoHasta <= InpRangoDesde || InpUltimaEntrada <= InpRangoHasta)
      return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtrD1); if(hEmaD1 != INVALID_HANDLE) IndicatorRelease(hEmaD1); }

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

// Maximo y minimo de las velas de hoy entre las horas [desde, hasta)
bool RangoDeHoy(datetime hoy, double &alto, double &bajo)
  {
   datetime ini = hoy + InpRangoDesde * 3600, fin = hoy + InpRangoHasta * 3600 - 1;
   MqlRates r[];
   int n = CopyRates(_Symbol, PERIOD_CURRENT, ini, fin, r);
   if(n < 4) return false;
   alto = r[0].high; bajo = r[0].low;
   for(int i = 1; i < n; i++) { alto = MathMax(alto, r[i].high); bajo = MathMin(bajo, r[i].low); }
   return true;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;

   MqlDateTime dt;
   TimeToStruct(t, dt);
   datetime hoy = t - (dt.hour * 3600 + dt.min * 60 + dt.sec);

   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      if(dt.hour >= InpCierre) trade.PositionClose(ticket);
      return;
     }
   if(dt.hour < InpRangoHasta || dt.hour >= InpUltimaEntrada || diaOperado == dt.day_of_year) return;

   double alto, bajo, atr[];
   if(!RangoDeHoy(hoy, alto, bajo) || CopyBuffer(hAtrD1, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   double rango = alto - bajo;
   if(rango < InpRangoMinAtr * atr[0] || rango > InpRangoMaxAtr * atr[0]) { diaOperado = dt.day_of_year; return; }

   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   bool largo = c1 > alto, corto = c1 < bajo;
   if(!largo && !corto) return;
   diaOperado = dt.day_of_year;
   if(hEmaD1 != INVALID_HANDLE)
     {
      double ema[];
      if(CopyBuffer(hEmaD1, 0, 1, 1, ema) < 1) return;
      double cD1 = iClose(_Symbol, PERIOD_D1, 1);
      if((largo && cD1 < ema[0]) || (corto && cD1 > ema[0])) return;   // ruptura contra la tendencia: el dia se descarta
     }

   int    dig = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      double dist = ask - bajo;
      if(dist <= 0) return;
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      double tp = InpObjetivoR > 0 ? NormalizeDouble(ask + InpObjetivoR * dist, dig) : 0;
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(bajo, dig), tp, "LAB_RupturaSesion");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      double dist = alto - bid;
      if(dist <= 0) return;
      double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
      if(lotes <= 0) return;
      double tp = InpObjetivoR > 0 ? NormalizeDouble(bid - InpObjetivoR * dist, dig) : 0;
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(alto, dig), tp, "LAB_RupturaSesion");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
